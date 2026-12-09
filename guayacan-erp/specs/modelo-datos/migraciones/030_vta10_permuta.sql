-- GuayacanERP · Migración 030 · VTA-10: registrar una permuta
-- Permiso comercial.registrar_permuta para el administrador y el contador (la API lo exige en POST /comercial/permutas/).
-- La compensación ya la valida y la aplica comercial.aplicar_permuta(); leer sigue abierto.
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/030_vta10_permuta.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo)
select 'comercial.registrar_permuta', 'Registrar permutas (compensar factura con documento soporte)', 'comercial'
where not exists (select 1 from nucleo.permiso where codigo = 'comercial.registrar_permuta');

insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'comercial.registrar_permuta'
where r.codigo in ('administrador', 'contador')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);

commit;
