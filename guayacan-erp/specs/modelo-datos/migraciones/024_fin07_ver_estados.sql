-- GuayacanERP · Migración 024 · FIN-07: ver los estados financieros
-- Permiso finanzas.ver_estados para el administrador, el contador y la familia (la API lo exige en
-- GET /finanzas/estado-resultados/ y GET /finanzas/balance/). Los cálculos ya están en la base.
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/024_fin07_ver_estados.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo)
select 'finanzas.ver_estados', 'Ver los estados financieros', 'finanzas'
where not exists (select 1 from nucleo.permiso where codigo = 'finanzas.ver_estados');

insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'finanzas.ver_estados'
where r.codigo in ('administrador', 'contador', 'familia')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);

commit;
