-- GuayacanERP · Migración 048 · NOM-05: cerrar el periodo de nómina
-- nomina.cerrar() cierra el periodo: cierra quien llama y aprueba quien contabilizó la causación (FIN-02); sin
-- causación contabilizada, rechazado. El permiso nomina.cerrar (administrador, familia, contador) ya venía en
-- datos_iniciales.
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/048_nom05_cerrar.sql
\set ON_ERROR_STOP 1
begin;


-- NOM-05: cierra quien llama (familia) y aprueba quien contabilizó la causación (contador, FIN-02), decisión del
-- usuario. proteger_periodo() exige las dos personas distintas, ningún agente y aprueba las liquidaciones.
create or replace function nomina.cerrar(p_periodo bigint) returns void language plpgsql as $$
declare v_p nomina.periodo_nomina; v_aprueba bigint;
begin
  select * into v_p from nomina.periodo_nomina where id = p_periodo for update;
  select aprobado_por into v_aprueba from finanzas.comprobante where id = v_p.comprobante_id and estado = 'contabilizado';
  if v_aprueba is null and v_p.estado not in ('cerrado', 'anulado') then
    raise exception 'El cierre de % necesita su causación liquidada (NOM-04) y contabilizada (FIN-02)', v_p.codigo;
  end if;
  update nomina.periodo_nomina set estado = 'cerrado', aprobado_por = v_aprueba where id = p_periodo;
end $$;
comment on function nomina.cerrar(bigint) is 'NOM-05: cierra el periodo; aprueba quien contabilizó la causación';

commit;
