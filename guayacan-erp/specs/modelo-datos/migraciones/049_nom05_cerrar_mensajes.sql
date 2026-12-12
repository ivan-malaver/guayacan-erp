-- GuayacanERP · Migración 049 · NOM-05: cierre con mensajes claros
-- nomina.cerrar() rechaza primero a un agente (2c) y, si cierra la misma persona que contabilizó la causación (2a),
-- lo dice con ese texto en vez de «dos personas distintas».
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/049_nom05_cerrar_mensajes.sql
\set ON_ERROR_STOP 1
begin;

-- NOM-05: cierra quien llama (familia) y aprueba quien contabilizó la causación (contador, FIN-02), decisión del
-- usuario. proteger_periodo() exige las dos personas distintas, ningún agente y aprueba las liquidaciones.
create or replace function nomina.cerrar(p_periodo bigint) returns void language plpgsql as $$
declare v_p nomina.periodo_nomina; v_aprueba bigint;
begin
  perform nucleo.exigir_persona('cerrar la nómina');
  select * into v_p from nomina.periodo_nomina where id = p_periodo for update;
  select aprobado_por into v_aprueba from finanzas.comprobante where id = v_p.comprobante_id and estado = 'contabilizado';
  if v_aprueba is null and v_p.estado not in ('cerrado', 'anulado') then
    raise exception 'El cierre de % necesita su causación liquidada (NOM-04) y contabilizada (FIN-02)', v_p.codigo;
  end if;
  if v_aprueba = nucleo.usuario_actual() then  -- 2a con un mensaje claro; proteger_periodo() lo exige igual
    raise exception 'Quien cierra el periodo % no puede ser quien contabilizó la causación: lo cierra otra persona', v_p.codigo;
  end if;
  update nomina.periodo_nomina set estado = 'cerrado', aprobado_por = v_aprueba where id = p_periodo;
end $$;
comment on function nomina.cerrar(bigint) is 'NOM-05: cierra el periodo; aprueba quien contabilizó la causación';

commit;
