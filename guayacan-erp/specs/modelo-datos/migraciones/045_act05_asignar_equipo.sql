-- GuayacanERP · Migración 045 · ACT-05: asignar un equipo a un trabajador
-- personal.asignar_equipo (administrador, encargado). Un activo tiene una sola asignación abierta; se entrega
-- operativo a un trabajador activo; la devolución se registra una vez y, en mal estado (3a), el activo queda dañado
-- con su orden correctiva.
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/045_act05_asignar_equipo.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo) select 'personal.asignar_equipo', 'Entregar y recibir equipos de los trabajadores', 'personal'
where not exists (select 1 from nucleo.permiso where codigo = 'personal.asignar_equipo');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'personal.asignar_equipo'
where r.codigo in ('administrador', 'encargado_finca')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);


-- ACT-05: un activo tiene una sola asignación abierta; se entrega operativo a un trabajador activo; la devolución se
-- registra una vez y, si vuelve en mal estado (3a), el activo queda dañado con su orden de trabajo correctiva
create unique index if not exists ux_asignacion_equipo_abierta on personal.asignacion_equipo (activo_id) where devuelto_en is null;
create or replace function personal.proteger_asignacion_equipo() returns trigger language plpgsql as $$
begin
  if tg_op = 'INSERT' then
    if (select estado from activos.activo where id = new.activo_id) <> 'operativo' then
      raise exception 'Solo se entrega un equipo operativo';
    end if;
    if (select fecha_retiro from terceros.empleado where id = new.empleado_id) <= current_date then
      raise exception 'El trabajador ya se retiró de la finca';
    end if;
    new.entregado_en := coalesce(new.entregado_en, now());
    new.devuelto_en := null; new.estado_devolucion := null;
    return new;
  end if;
  if old.devuelto_en is not null then raise exception 'La devolución de este equipo ya se registró'; end if;
  if (new.activo_id, new.empleado_id, new.entregado_en, new.estado_entrega) is distinct from (old.activo_id, old.empleado_id, old.entregado_en, old.estado_entrega) then
    raise exception 'La entrega no cambia: registre la devolución';
  end if;
  if new.devuelto_en is not null and new.estado_devolucion is null then raise exception 'La devolución lleva el estado del equipo'; end if;
  if new.estado_devolucion is not null then new.devuelto_en := coalesce(new.devuelto_en, now()); end if;
  if new.estado_devolucion = 'malo' then
    update activos.activo set estado = 'danado' where id = new.activo_id;
    insert into activos.orden_trabajo (predio_id, activo_id, tipo, descripcion)
    values (new.predio_id, new.activo_id, 'correctivo', 'Devuelto en mal estado por el trabajador ' || new.empleado_id);
  end if;
  return new;
end $$;
drop trigger if exists tg_asignacion_equipo_proteger on personal.asignacion_equipo;
create trigger tg_asignacion_equipo_proteger before insert or update on personal.asignacion_equipo for each row execute function personal.proteger_asignacion_equipo();

commit;
