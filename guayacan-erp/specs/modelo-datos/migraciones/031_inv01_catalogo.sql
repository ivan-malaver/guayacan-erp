-- GuayacanERP · Migración 031 · INV-01: gestionar productos, unidades y bodegas
-- inventario.gestionar_catalogo (administrador, encargado de finca): crear y cambiar productos y bodegas de la finca.
-- inventario.gestionar_catalogo_compartido (administrador): unidades de medida y categorías, que comparten todas las fincas.
-- Leer sigue abierto.
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/031_inv01_catalogo.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo)
select v.codigo, v.nombre, 'inventario' from (values
  ('inventario.gestionar_catalogo', 'Crear y cambiar productos y bodegas de la finca'),
  ('inventario.gestionar_catalogo_compartido', 'Crear y cambiar unidades y categorías (todas las fincas)')) v(codigo, nombre)
where not exists (select 1 from nucleo.permiso p where p.codigo = v.codigo);

insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on (r.codigo, p.codigo) in (
  ('administrador', 'inventario.gestionar_catalogo'), ('encargado_finca', 'inventario.gestionar_catalogo'),
  ('administrador', 'inventario.gestionar_catalogo_compartido'))
where not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);

commit;
