-- GuayacanERP · Migración 080 · SEG-04 y SEG-06: incidentes y corridas de pruebas
-- seguridad.proteger_incidente() exige persona, lecciones y, con datos personales, el reporte a la SIC antes de
-- cerrar; seguridad.avisar_prueba_fallida() alerta cuando una corrida trae fallas.
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/080_seg04_seg06_seguridad.sql
\set ON_ERROR_STOP 1
begin;

-- SEG-04 pasos 4 y 5: el incidente se cierra una vez, por una persona y con lecciones aprendidas; 4a: si hubo datos
-- personales comprometidos, primero se registra el reporte a la SIC (Ley 1581).
create or replace function seguridad.proteger_incidente() returns trigger language plpgsql as $$
begin
  if tg_op = 'DELETE' then raise exception 'Un incidente de seguridad no se borra'; end if;
  if old.estado = 'cerrado' then raise exception 'El incidente % ya está cerrado', old.id; end if;
  if new.estado = 'cerrado' then
    perform nucleo.exigir_persona('cerrar un incidente de seguridad');
    if new.datos_personales_afectados and new.reportado_sic_en is null then
      raise exception 'El incidente % comprometió datos personales: registre la fecha del reporte a la SIC antes de cerrarlo', old.id;
    end if;
    if nullif(btrim(new.lecciones), '') is null then raise exception 'Para cerrar el incidente % escriba las lecciones aprendidas', old.id; end if;
    new.cerrado_en := now();
  end if;
  return new;
end $$;
drop trigger if exists tg_incidente_proteger on seguridad.incidente;
create trigger tg_incidente_proteger before update or delete on seguridad.incidente for each row execute function seguridad.proteger_incidente();

-- SEG-06 1a: una corrida con fallas deja una alerta para el líder técnico.
create or replace function seguridad.avisar_prueba_fallida() returns trigger language plpgsql as $$
begin
  if new.fallidas > 0 or new.hallazgos_criticos > 0 then
    insert into seguridad.alerta_seguridad (tipo, severidad, fuente, detalle)
    values ('otro', case when new.hallazgos_criticos > 0 or new.entorno = 'produccion' then 'alta' else 'media' end, 'monitoreo',
            jsonb_build_object('motivo', 'corrida de pruebas con fallas', 'ejecucion_id', new.id, 'tipo', new.tipo, 'suite', new.suite,
                               'version', new.version_sistema, 'fallidas', new.fallidas, 'hallazgos_criticos', new.hallazgos_criticos));
  end if;
  return null;
end $$;
drop trigger if exists tg_ejecucion_prueba_aviso on seguridad.ejecucion_prueba;
create trigger tg_ejecucion_prueba_aviso after insert on seguridad.ejecucion_prueba for each row execute function seguridad.avisar_prueba_fallida();

commit;
