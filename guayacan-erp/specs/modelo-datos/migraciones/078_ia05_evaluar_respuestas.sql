-- GuayacanERP · Migración 078 · IA-05: evaluar las respuestas de los agentes
-- Permiso ia.evaluar_respuestas (administrador): su evaluación queda como del administrador y su corrección
-- alimenta la base de conocimiento.
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/078_ia05_evaluar_respuestas.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo) select 'ia.evaluar_respuestas', 'Revisar y corregir las respuestas de los agentes', 'ia'
where not exists (select 1 from nucleo.permiso where codigo = 'ia.evaluar_respuestas');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'ia.evaluar_respuestas'
where r.codigo in ('administrador')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);


commit;
