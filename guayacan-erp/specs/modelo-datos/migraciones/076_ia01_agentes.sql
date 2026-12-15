-- GuayacanERP · Migración 076 · IA-01: configurar un agente y sus herramientas
-- Permiso ia.configurar_agentes (administrador).
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/076_ia01_agentes.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo) select 'ia.configurar_agentes', 'Configurar agentes de IA y sus herramientas', 'ia'
where not exists (select 1 from nucleo.permiso where codigo = 'ia.configurar_agentes');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'ia.configurar_agentes'
where r.codigo in ('administrador')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);


commit;
