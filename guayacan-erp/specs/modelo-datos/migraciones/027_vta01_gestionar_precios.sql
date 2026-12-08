-- GuayacanERP · Migración 027 · VTA-01: gestionar listas y precios con vigencia
-- Permiso comercial.gestionar_precios para el administrador (la API lo exige en
-- POST, PUT y PATCH de /comercial/listas-precios/ y /comercial/precios-producto/). El servicio cierra el precio
-- vigente y crea el nuevo; leer sigue abierto.
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/027_vta01_gestionar_precios.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo)
select 'comercial.gestionar_precios', 'Crear listas y cambiar precios', 'comercial'
where not exists (select 1 from nucleo.permiso where codigo = 'comercial.gestionar_precios');

insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'comercial.gestionar_precios'
where r.codigo = 'administrador'
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);

commit;
