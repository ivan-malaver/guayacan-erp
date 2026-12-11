-- GuayacanERP · Migración 036 · INV-05: hacer un conteo físico
-- Al abrir el conteo la base congela lo que dice el sistema de cada lote de la bodega (un conteo abierto por bodega);
-- la cantidad contada queda vacía hasta contarla; un lote de otra bodega es hallazgo (no se ajusta solo). Cerrar exige
-- todo contado; ajustar (inventario.ajustar_inventario, ya existe) crea un movimiento de ajuste por diferencia.
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/036_inv05_conteo_fisico.sql
\set ON_ERROR_STOP 1
begin;

alter table inventario.conteo_detalle alter column cantidad_contada drop not null;
alter table inventario.conteo_detalle add column if not exists hallazgo boolean not null default false;
comment on column inventario.conteo_detalle.cantidad_sistema is 'Lo que decía el sistema al abrir el conteo (la pone la base)';
comment on column inventario.conteo_detalle.cantidad_contada is 'Lo encontrado; vacío mientras el lote no se ha contado';
comment on column inventario.conteo_detalle.hallazgo is 'Lote encontrado que el sistema no tenía en esta bodega: se revisa su origen y no se ajusta solo';
drop index if exists inventario.ux_conteo_fisico_abierto;

-- 2.8 INV-05 conteo físico: en_curso -> cerrado -> ajustado. Al abrir se congela lo que dice el sistema de cada lote de
-- la bodega; un conteo abierto por bodega. Un lote de otra bodega es hallazgo (2a): se revisa y no se ajusta solo.
create unique index ux_conteo_fisico_abierto on inventario.conteo_fisico (bodega_id) where estado = 'en_curso';
create or replace function inventario.congelar_conteo() returns trigger language plpgsql as $$
begin
  insert into inventario.conteo_detalle (predio_id, conteo_fisico_id, lote_inventario_id, cantidad_sistema)
  select new.predio_id, new.id, l.id, l.cantidad_disponible + l.cantidad_reservada
  from inventario.lote_inventario l where l.bodega_id = new.bodega_id and l.cantidad_disponible + l.cantidad_reservada > 0;
  return null;
end $$;
drop trigger if exists tg_conteo_congelar on inventario.conteo_fisico;
create trigger tg_conteo_congelar after insert on inventario.conteo_fisico for each row execute function inventario.congelar_conteo();

create or replace function inventario.proteger_conteo() returns trigger language plpgsql as $$
begin
  if new.bodega_id <> old.bodega_id then raise exception 'La bodega de un conteo no cambia: abra otro conteo'; end if;
  if new.estado <> old.estado and (old.estado, new.estado) not in (('en_curso', 'cerrado'), ('cerrado', 'ajustado')) then
    raise exception 'Un conteo % no pasa a %', old.estado, new.estado;
  end if;
  return new;
end $$;
drop trigger if exists tg_conteo_proteger on inventario.conteo_fisico;
create trigger tg_conteo_proteger before update on inventario.conteo_fisico for each row execute function inventario.proteger_conteo();

create or replace function inventario.preparar_detalle_conteo() returns trigger language plpgsql as $$
declare v_conteo inventario.conteo_fisico; v_lote inventario.lote_inventario;
begin
  select * into v_conteo from inventario.conteo_fisico where id = new.conteo_fisico_id;
  if tg_op = 'UPDATE' then
    new.lote_inventario_id := old.lote_inventario_id; new.cantidad_sistema := old.cantidad_sistema; new.hallazgo := old.hallazgo;
    if current_setting('guayacan.ajustando_conteo', true) = 'si' then  -- ajustar_conteo() enlaza el movimiento
      new.cantidad_contada := old.cantidad_contada;
      return new;
    end if;
    if v_conteo.estado <> 'en_curso' then raise exception 'El conteo % está %: ya no se cuenta', v_conteo.id, v_conteo.estado; end if;
    new.movimiento_ajuste_id := old.movimiento_ajuste_id;
  else
    if v_conteo.estado <> 'en_curso' then raise exception 'El conteo % está %: ya no se cuenta', v_conteo.id, v_conteo.estado; end if;
    if pg_trigger_depth() = 1 then  -- lo que manda el usuario; congelar_conteo() ya trae la cantidad del sistema
      -- lote que no estaba al abrir: si es de esta bodega (entró después) cuenta su saldo; si no, es hallazgo
      select * into v_lote from inventario.lote_inventario where id = new.lote_inventario_id;
      new.hallazgo := v_lote.bodega_id <> v_conteo.bodega_id;
      new.cantidad_sistema := case when new.hallazgo then 0 else v_lote.cantidad_disponible + v_lote.cantidad_reservada end;
    end if;
  end if;
  if new.cantidad_contada < 0 then raise exception 'La cantidad contada no puede ser negativa'; end if;
  return new;
end $$;
drop trigger if exists tg_conteo_detalle_preparar on inventario.conteo_detalle;
create trigger tg_conteo_detalle_preparar before insert or update on inventario.conteo_detalle for each row execute function inventario.preparar_detalle_conteo();

-- INV-05 paso 3: cerrar exige todos los lotes contados (el que no aparezca se cuenta en cero)
create or replace function inventario.cerrar_conteo(p_conteo bigint) returns void language plpgsql as $$
declare v_faltan integer;
begin
  select count(*) into v_faltan from inventario.conteo_detalle where conteo_fisico_id = p_conteo and cantidad_contada is null;
  if v_faltan > 0 then raise exception 'Faltan % lotes por contar: el que no aparezca se cuenta en cero', v_faltan; end if;
  update inventario.conteo_fisico set estado = 'cerrado' where id = p_conteo;
  if not found then raise exception 'El conteo % no existe', p_conteo; end if;
end $$;

-- INV-05 paso 4: una persona aprueba los ajustes; cada diferencia (menos los hallazgos) es un movimiento del kardex
create or replace function inventario.ajustar_conteo(p_conteo bigint) returns integer language plpgsql as $$
declare d record; v_mov bigint; n integer := 0;
begin
  if nucleo.agente_actual() is not null then raise exception 'Solo una persona aprueba los ajustes de un conteo'; end if;
  if (select estado from inventario.conteo_fisico where id = p_conteo for update) is distinct from 'cerrado' then
    raise exception 'Solo se ajusta un conteo cerrado';
  end if;
  for d in select c.*, l.costo_unitario from inventario.conteo_detalle c join inventario.lote_inventario l on l.id = c.lote_inventario_id
           where c.conteo_fisico_id = p_conteo and not c.hallazgo and c.cantidad_contada <> c.cantidad_sistema loop
    perform set_config('guayacan.ajustando_conteo', 'si', true);
    insert into inventario.movimiento_inventario (predio_id, lote_inventario_id, tipo, cantidad, costo_unitario, documento_tipo, documento_id, usuario_id, observacion)
    values (d.predio_id, d.lote_inventario_id, case when d.cantidad_contada > d.cantidad_sistema then 'ajuste_entrada' else 'ajuste_salida' end,
            abs(d.cantidad_contada - d.cantidad_sistema), d.costo_unitario, 'conteo_fisico', p_conteo, nucleo.usuario_actual(), 'Conteo físico')
    returning id into v_mov;
    update inventario.conteo_detalle set movimiento_ajuste_id = v_mov where id = d.id;
    n := n + 1;
  end loop;
  perform set_config('guayacan.ajustando_conteo', 'no', true);
  update inventario.conteo_fisico set estado = 'ajustado' where id = p_conteo;
  return n;
end $$;

commit;
