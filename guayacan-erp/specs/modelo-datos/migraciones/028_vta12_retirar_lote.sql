-- GuayacanERP · Migración 028 · VTA-12: retirar un lote del mercado
-- Permiso comercial.retirar_lote para el administrador (la API lo exige en
-- POST /comercial/retiros-lote/, PATCH .../{id}/avisos/{aviso}/ y POST .../{id}/cerrar/). El bloqueo y los
-- avisos ya los hace comercial.abrir_retiro(); leer sigue abierto.
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/028_vta12_retirar_lote.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo)
select 'comercial.retirar_lote', 'Retirar lotes del mercado y registrar los avisos', 'comercial'
where not exists (select 1 from nucleo.permiso where codigo = 'comercial.retirar_lote');

insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'comercial.retirar_lote'
where r.codigo = 'administrador'
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);

commit;
