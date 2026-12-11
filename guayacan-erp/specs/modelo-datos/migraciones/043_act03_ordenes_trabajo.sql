-- GuayacanERP · Migración 043 · ACT-03: generar y cerrar órdenes de mantenimiento
-- activos.gestionar_mantenimiento (administrador, encargado) genera, abre y cierra órdenes; los repuestos los
-- registra quien tiene activos.registrar_uso. Toda orden llega como tarea; los repuestos salen del inventario con su
-- movimiento de kardex (3a) y suman su costo.
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/043_act03_ordenes_trabajo.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo) select 'activos.gestionar_mantenimiento', 'Generar, abrir y cerrar órdenes de mantenimiento', 'activos'
where not exists (select 1 from nucleo.permiso where codigo = 'activos.gestionar_mantenimiento');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'activos.gestionar_mantenimiento'
where r.codigo in ('administrador', 'encargado_finca')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);


-- ACT-03: toda orden de trabajo llega como tarea al responsable (la del plan ya la trae; la correctiva hecha a mano la
-- crea aquí). Los repuestos salen del inventario con su movimiento de kardex (3a), del lote que vence primero, y suman
-- su costo a la orden; solo mientras la orden está abierta, y no se editan.
create or replace function activos.preparar_orden_trabajo() returns trigger language plpgsql as $$
begin
  if new.tarea_id is null then
    insert into personal.tarea (predio_id, titulo, proceso, fecha, activo_id, origen, prioridad)
    select new.predio_id, left(new.descripcion, 100) || ' · ' || a.nombre, 'mantenimiento', current_date, new.activo_id, 'orden_trabajo',
           case when new.tipo = 'correctivo' then 'alta' else 'media' end
    from activos.activo a where a.id = new.activo_id
    returning id into new.tarea_id;
  end if;
  return new;
end $$;
drop trigger if exists tg_orden_trabajo_preparar on activos.orden_trabajo;
create trigger tg_orden_trabajo_preparar before insert on activos.orden_trabajo for each row execute function activos.preparar_orden_trabajo();

create or replace function activos.salida_repuesto() returns trigger language plpgsql as $$
declare v_orden activos.orden_trabajo; v_lote inventario.lote_inventario;
begin
  select * into v_orden from activos.orden_trabajo where id = new.orden_id for update;
  if v_orden.estado not in ('abierta', 'en_curso') then raise exception 'La orden de trabajo % está %: ya no lleva repuestos', v_orden.id, v_orden.estado; end if;
  select * into v_lote from inventario.lote_inventario
  where producto_id = new.producto_id and estado = 'disponible' and cantidad_disponible >= new.cantidad
  order by fecha_vencimiento nulls last, id limit 1 for update;
  if not found then raise exception 'No hay un lote del repuesto con % disponibles: recíbalo primero en bodega (CMP-03)', new.cantidad; end if;
  insert into inventario.movimiento_inventario (predio_id, lote_inventario_id, tipo, cantidad, costo_unitario, documento_tipo, documento_id, usuario_id)
  values (new.predio_id, v_lote.id, 'consumo_interno', new.cantidad, v_lote.costo_unitario, 'orden_trabajo', new.orden_id, nucleo.usuario_actual())
  returning id into new.movimiento_id;
  update activos.orden_trabajo set costo_repuestos = costo_repuestos + round(new.cantidad * v_lote.costo_unitario, 2) where id = new.orden_id;
  return new;
end $$;
drop trigger if exists tg_repuesto_salida on activos.repuesto_orden;
create trigger tg_repuesto_salida before insert on activos.repuesto_orden for each row execute function activos.salida_repuesto();
drop trigger if exists tg_repuesto_inmutable on activos.repuesto_orden;
create trigger tg_repuesto_inmutable before update or delete on activos.repuesto_orden for each row execute function nucleo.impedir_cambio();

commit;
