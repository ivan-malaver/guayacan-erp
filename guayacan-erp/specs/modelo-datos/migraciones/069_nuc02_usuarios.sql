-- GuayacanERP · Migración 069 · NUC-02: gestionar usuarios, roles y permisos
-- Permiso nucleo.gestionar_usuarios (administrador): sin él la API no deja crear usuarios ni asignar roles o
-- permisos.
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/069_nuc02_usuarios.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo) select 'nucleo.gestionar_usuarios', 'Crear usuarios y asignar roles y permisos', 'nucleo'
where not exists (select 1 from nucleo.permiso where codigo = 'nucleo.gestionar_usuarios');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'nucleo.gestionar_usuarios'
where r.codigo in ('administrador')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);


commit;
