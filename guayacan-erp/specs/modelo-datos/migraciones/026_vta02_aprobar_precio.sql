-- GuayacanERP · Migración 026 · VTA-02: aprobar o rechazar una propuesta de precio
-- Permiso comercial.aprobar_precio para el administrador (la API lo exige en
-- POST /comercial/propuestas-precio/{id}/aprobar/ y .../rechazar/). El precio lo aplica comercial.aplicar_propuesta_precio(),
-- que ya está en la base.
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/026_vta02_aprobar_precio.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo)
select 'comercial.aprobar_precio', 'Aprobar y rechazar propuestas de precio', 'comercial'
where not exists (select 1 from nucleo.permiso where codigo = 'comercial.aprobar_precio');

insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'comercial.aprobar_precio'
where r.codigo = 'administrador'
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);

commit;
