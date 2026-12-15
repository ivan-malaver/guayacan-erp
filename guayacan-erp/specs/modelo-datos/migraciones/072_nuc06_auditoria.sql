-- GuayacanERP · Migración 072 · NUC-06: consultar la auditoría
-- Permiso nucleo.ver_auditoria (administrador, contador).
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/072_nuc06_auditoria.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo) select 'nucleo.ver_auditoria', 'Consultar la auditoría de cambios', 'nucleo'
where not exists (select 1 from nucleo.permiso where codigo = 'nucleo.ver_auditoria');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'nucleo.ver_auditoria'
where r.codigo in ('administrador', 'contador')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);


commit;
