-- GuayacanERP · Migración 087 · SEG-03 2b: las exportaciones quedan en la auditoría
-- nucleo.registrar_exportacion() deja la fila «exportar» que vigila seguridad.vigilar_exportaciones() (20 en una hora:
-- alerta y cierre de sesiones). nomina.registrar_descarga() (NOM-07, la única exportación de hoy) la llama.
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/087_seg03_exportaciones.sql
\set ON_ERROR_STOP 1
begin;

-- SEG-03 2b: toda exportación de datos deja su fila en la auditoría; seguridad.vigilar_exportaciones() la cuenta
create or replace function nucleo.registrar_exportacion(p_tabla text, p_registro bigint, p_detalle jsonb) returns void language sql as $$
  insert into nucleo.auditoria (esquema_tabla, registro_id, accion, datos_despues, usuario_id, agente_id)
  values (p_tabla, p_registro, 'exportar', p_detalle, nucleo.usuario_actual(), nucleo.agente_actual()) $$;

create or replace function nomina.registrar_descarga(p_periodo bigint, p_formato text, p_url text) returns bigint language plpgsql as $$
declare v_p nomina.periodo_nomina; v_id bigint;
begin
  perform nucleo.exigir_persona('descargar la nómina');
  select * into v_p from nomina.periodo_nomina where id = p_periodo;
  if v_p.estado is distinct from 'cerrado' then
    raise exception 'El periodo % está %: la PILA y la exportación salen del periodo cerrado (NOM-05)', v_p.codigo, v_p.estado;
  end if;
  if p_formato = 'pila' then
    insert into nomina.planilla_pila (periodo_id, archivo_url) values (p_periodo, p_url) returning id into v_id;
  else
    insert into nomina.exportacion_nomina (periodo_id, formato, archivo_url, generado_por)
    values (p_periodo, p_formato, p_url, nucleo.usuario_actual()) returning id into v_id;
  end if;
  perform nucleo.registrar_exportacion('nomina.periodo_nomina', p_periodo, jsonb_build_object('formato', p_formato, 'archivo', p_url));
  return v_id;
end $$;

commit;
