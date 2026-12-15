-- GuayacanERP · Migración 063 · TER-04: roles del tercero
-- terceros.marcar_rol() marca es_cliente, es_proveedor o es_empleado al dar el rol; permiso
-- terceros.gestionar_empleados (administrador, contador).
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/063_ter04_roles_tercero.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo) select 'terceros.gestionar_empleados', 'Registrar empleados con su cargo, salario o jornal', 'terceros'
where not exists (select 1 from nucleo.permiso where codigo = 'terceros.gestionar_empleados');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'terceros.gestionar_empleados'
where r.codigo in ('administrador', 'contador')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);
-- Terceros que ya tenían el rol antes de esta migración
update terceros.tercero t set es_cliente = true where not es_cliente and exists (select 1 from terceros.cliente r where r.tercero_id = t.id);
update terceros.tercero t set es_proveedor = true where not es_proveedor and exists (select 1 from terceros.proveedor r where r.tercero_id = t.id);
update terceros.tercero t set es_empleado = true where not es_empleado and exists (select 1 from terceros.empleado r where r.tercero_id = t.id);

-- TER-04 paso 3: dar un rol al tercero lo habilita en pedidos, compras o tareas (es_cliente, es_proveedor, es_empleado).
create or replace function terceros.marcar_rol() returns trigger language plpgsql as $$
begin
  execute format('update terceros.tercero set %I = true where id = $1 and not %I', 'es_' || tg_table_name, 'es_' || tg_table_name)
    using new.tercero_id;
  return null;
end $$;
drop trigger if exists tg_cliente_marcar_rol on terceros.cliente;
create trigger tg_cliente_marcar_rol after insert on terceros.cliente for each row execute function terceros.marcar_rol();
drop trigger if exists tg_proveedor_marcar_rol on terceros.proveedor;
create trigger tg_proveedor_marcar_rol after insert on terceros.proveedor for each row execute function terceros.marcar_rol();
drop trigger if exists tg_empleado_marcar_rol on terceros.empleado;
create trigger tg_empleado_marcar_rol after insert on terceros.empleado for each row execute function terceros.marcar_rol();

commit;
