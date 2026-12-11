-- GuayacanERP · Migración 038 · CMP-02: crear y aprobar una orden de compra
-- compras.crear_orden (administrador, encargado de finca) crea la orden en borrador con sus líneas (consecutivo
-- OC-AAAA-n y total los pone la base); compras.aprobar_orden (administrador) la aprueba o la anula con motivo; solo
-- personas. Las líneas cambian solo en borrador.
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/038_cmp02_orden_compra.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo) select 'compras.crear_orden', 'Crear órdenes de compra en borrador', 'compras'
where not exists (select 1 from nucleo.permiso where codigo = 'compras.crear_orden');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'compras.crear_orden'
where r.codigo in ('administrador', 'encargado_finca')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);
insert into nucleo.permiso (codigo, nombre, modulo) select 'compras.aprobar_orden', 'Aprobar o anular órdenes de compra', 'compras'
where not exists (select 1 from nucleo.permiso where codigo = 'compras.aprobar_orden');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'compras.aprobar_orden'
where r.codigo in ('administrador')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);
alter table compras.orden_compra add column if not exists motivo_anulacion text;
comment on column compras.orden_compra.motivo_anulacion is 'Por qué se anuló (rechazo de la orden o saldo que ya no llegará)';


-- CMP-02: la orden nace en borrador con su consecutivo OC-AAAA-n; solo una persona la aprueba o la anula (con motivo);
-- las líneas se cambian solo en borrador y la base mantiene el total. Recibir (CMP-03) la pasa a parcial o recibida.
create or replace function compras.preparar_orden() returns trigger language plpgsql as $$
begin
  if new.estado <> 'borrador' then raise exception 'Una orden de compra nace en borrador'; end if;
  new.fecha := coalesce(new.fecha, current_date);
  if coalesce(new.numero, '') = '' then
    perform pg_advisory_xact_lock(hashtext('orden_compra'), new.predio_id::integer);
    new.numero := 'OC-' || to_char(new.fecha, 'YYYY') || '-' || (coalesce((select max(split_part(numero, '-', 3)::integer)
      from compras.orden_compra where predio_id = new.predio_id and numero ~ ('^OC-' || to_char(new.fecha, 'YYYY') || '-[0-9]+$')), 0) + 1);
  end if;
  return new;
end $$;
drop trigger if exists tg_orden_compra_preparar on compras.orden_compra;
create trigger tg_orden_compra_preparar before insert on compras.orden_compra for each row execute function compras.preparar_orden();

create or replace function compras.proteger_orden() returns trigger language plpgsql as $$
begin
  if old.estado in ('recibida', 'anulada') then raise exception 'La orden % está % y ya no cambia', old.numero, old.estado; end if;
  if old.estado <> 'borrador' and (new.proveedor_id, new.fecha, new.numero) is distinct from (old.proveedor_id, old.fecha, old.numero) then
    raise exception 'La orden % ya no es borrador: no se cambian proveedor, fecha ni número', old.numero;
  end if;
  if new.estado = old.estado then return new; end if;
  case new.estado
    when 'aprobada' then
      if old.estado <> 'borrador' then raise exception 'Solo se aprueba una orden en borrador'; end if;
      perform nucleo.exigir_persona('aprobar una orden de compra');
      if not exists (select 1 from compras.orden_compra_detalle where orden_compra_id = new.id) then
        raise exception 'La orden % no tiene líneas', new.numero;
      end if;
      new.aprobado_por := nucleo.usuario_actual();
    when 'anulada' then
      perform nucleo.exigir_persona('anular una orden de compra');
      if coalesce(btrim(new.motivo_anulacion), '') = '' then raise exception 'Anular una orden de compra exige el motivo'; end if;
    else
      if current_setting('guayacan.recibiendo_compra', true) is distinct from 'si' then
        raise exception 'Una orden pasa a % solo al recibir la compra', new.estado;
      end if;
  end case;
  return new;
end $$;
drop trigger if exists tg_orden_compra_proteger on compras.orden_compra;
create trigger tg_orden_compra_proteger before update on compras.orden_compra for each row execute function compras.proteger_orden();
create or replace function compras.aprobar_orden(p_orden bigint) returns void language plpgsql as $$
declare v_estado text;
begin
  select estado into v_estado from compras.orden_compra where id = p_orden for update;
  if v_estado is distinct from 'borrador' then raise exception 'Solo se aprueba una orden en borrador (está %)', v_estado; end if;
  update compras.orden_compra set estado = 'aprobada' where id = p_orden;
end $$;

create or replace function compras.proteger_linea_orden() returns trigger language plpgsql as $$
declare v_orden compras.orden_compra; v_linea compras.orden_compra_detalle := coalesce(new, old);
begin
  select * into v_orden from compras.orden_compra where id = v_linea.orden_compra_id for update;
  if current_setting('guayacan.recibiendo_compra', true) = 'si' then return new; end if;
  if v_orden.estado <> 'borrador' then raise exception 'La orden % ya no es borrador: sus líneas no cambian', v_orden.numero; end if;
  if tg_op <> 'DELETE' then
    if new.cantidad <= 0 or new.precio_unitario < 0 then raise exception 'La línea lleva cantidad positiva y precio no negativo'; end if;
    new.cantidad_recibida := 0;
  end if;
  return coalesce(new, old);
end $$;
drop trigger if exists tg_orden_linea_proteger on compras.orden_compra_detalle;
create trigger tg_orden_linea_proteger before insert or update or delete on compras.orden_compra_detalle for each row execute function compras.proteger_linea_orden();

create or replace function compras.totalizar_orden() returns trigger language plpgsql as $$
begin
  update compras.orden_compra o set total = (select coalesce(sum(round(d.cantidad * d.precio_unitario, 2)), 0)
    from compras.orden_compra_detalle d where d.orden_compra_id = o.id)
  where o.id = coalesce(new.orden_compra_id, old.orden_compra_id) and o.estado = 'borrador';
  return null;
end $$;
drop trigger if exists tg_orden_linea_total on compras.orden_compra_detalle;
create trigger tg_orden_linea_total after insert or update or delete on compras.orden_compra_detalle for each row execute function compras.totalizar_orden();

commit;
