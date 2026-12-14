-- GuayacanERP · Migración 059 · PER-09: registrar la jornada con el carné
-- Permiso personal.aprobar_jornada (administrador y encargado de finca; decisión del usuario). Columna
-- jornada.observacion. personal.calcular_jornada(): la jornada que no llega del carné en portería es manual y
-- necesita observación (también al corregir entrada o salida); solo se aprueba con salida; las horas se recalculan
-- si cambian entrada o salida.
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/059_per09_jornada.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo) select 'personal.aprobar_jornada', 'Aprobar jornadas y registrarlas o corregirlas a mano', 'personal'
where not exists (select 1 from nucleo.permiso where codigo = 'personal.aprobar_jornada');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'personal.aprobar_jornada'
where r.codigo in ('administrador', 'encargado_finca')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);
alter table personal.jornada add column if not exists observacion text;
comment on column personal.jornada.observacion is 'Por qué se registró o corrigió a mano (obligatoria en la jornada manual)';

create or replace function personal.calcular_jornada() returns trigger language plpgsql as $$
begin
  if tg_op = 'UPDATE' and old.aprobada_en is not null then raise exception 'La jornada % ya fue aprobada: no se edita', old.id; end if;
  -- PER-09 2a: lo que no llega del carné en portería (pg_trigger_depth() = 1: escrito directo) es manual y dice por qué
  if pg_trigger_depth() = 1 and (tg_op = 'INSERT' or (new.entrada, new.salida) is distinct from (old.entrada, old.salida)) then
    if tg_op = 'INSERT' then new.metodo_registro := 'manual'; end if;
    if nullif(btrim(new.observacion), '') is null or (tg_op = 'UPDATE' and new.observacion is not distinct from old.observacion) then
      raise exception 'La jornada registrada o corregida a mano necesita una observación que diga por qué';
    end if;
  end if;
  if new.salida is not null and (new.horas is null or tg_op = 'UPDATE' and (new.entrada, new.salida) is distinct from (old.entrada, old.salida)) then
    new.horas := round(extract(epoch from new.salida - new.entrada) / 3600.0, 2);
  end if;
  if new.aprobada_por is not null and new.aprobada_en is null then
    perform nucleo.exigir_persona('aprobar jornadas');
    if new.salida is null then raise exception 'La jornada % sigue abierta: se aprueba cuando tiene salida', new.id; end if;
    new.aprobada_en := now();
  end if;
  return new;
end $$;

commit;
