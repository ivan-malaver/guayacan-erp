-- GuayacanERP · Migración 071 · NUC-04: encender o apagar una función
-- Permiso nucleo.gestionar_funciones (administrador).
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/071_nuc04_funciones.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo) select 'nucleo.gestionar_funciones', 'Encender o apagar funciones de la finca', 'nucleo'
where not exists (select 1 from nucleo.permiso where codigo = 'nucleo.gestionar_funciones');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'nucleo.gestionar_funciones'
where r.codigo in ('administrador')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);


commit;
