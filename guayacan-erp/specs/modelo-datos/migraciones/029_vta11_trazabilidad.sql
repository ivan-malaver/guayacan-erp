-- GuayacanERP · Migración 029 · VTA-11: consultar la trazabilidad de un lote
-- Permiso comercial.ver_trazabilidad para el administrador (la API lo exige en GET /comercial/trazabilidad/{lote}/,
-- que muestra a qué pedidos y clientes llegó el lote). La consulta pública por QR no lleva datos de clientes.
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/029_vta11_trazabilidad.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo)
select 'comercial.ver_trazabilidad', 'Ver a qué pedidos y clientes llegó cada lote', 'comercial'
where not exists (select 1 from nucleo.permiso where codigo = 'comercial.ver_trazabilidad');

insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'comercial.ver_trazabilidad'
where r.codigo = 'administrador'
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);

commit;
