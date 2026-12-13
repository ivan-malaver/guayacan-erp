-- GuayacanERP · Migración 054 · PER-01: configurar áreas de responsabilidad y matriz RACI
-- Permiso personal.configurar_areas (solo administrador). personal.validar_miembro_area(): un miembro nuevo cierra el día
-- anterior la membresía vigente de la misma persona y, si entra como responsable, al responsable vigente, que sigue como
-- miembro sin serlo; después solo se cierra la vigencia y nada se borra. personal.proteger_area(): las áreas no se borran.
-- Decisiones del usuario: solo el administrador escribe, la base cierra al anterior, no se borran miembros ni áreas.
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/054_per01_areas.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo) select 'personal.configurar_areas', 'Configurar las áreas, sus miembros y la matriz RACI', 'personal'
where not exists (select 1 from nucleo.permiso where codigo = 'personal.configurar_areas');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'personal.configurar_areas'
where r.codigo in ('administrador')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);

-- PER-01: la membresía es historia. Un miembro nuevo cierra el día anterior lo que reemplaza: la membresía vigente de la
-- misma persona en el área y, si entra como responsable, al responsable vigente, que sigue como miembro sin serlo (2a).
-- Nunca hay dos responsables a la vez. Después solo se cierra la vigencia (hasta) y nada se borra
create or replace function personal.validar_miembro_area() returns trigger language plpgsql as $$
declare m personal.miembro_area;
begin
  if tg_op = 'DELETE' then
    raise exception 'Los miembros del área no se borran: cierre su vigencia con la fecha hasta';
  end if;
  if new.hasta < new.desde then
    raise exception 'La fecha hasta no puede ser anterior a la fecha desde';
  end if;
  if tg_op = 'UPDATE' then
    if (new.area_id, new.empleado_id, new.es_responsable, new.desde) is distinct from (old.area_id, old.empleado_id, old.es_responsable, old.desde) then
      raise exception 'Para cambiar el área, la persona, el responsable o la fecha desde agregue un miembro nuevo; aquí solo se cierra la vigencia';
    end if;
    return new;
  end if;
  for m in select * from personal.miembro_area x where x.area_id = new.area_id
             and (x.empleado_id = new.empleado_id or (new.es_responsable and x.es_responsable))
             and (x.hasta is null or x.hasta >= new.desde) for update loop
    if m.desde >= new.desde then
      raise exception 'Ya hay una membresía o un responsable del área desde el % o después: el miembro nuevo debe empezar más tarde', m.desde;
    end if;
    update personal.miembro_area set hasta = new.desde - 1 where id = m.id;
    if m.es_responsable and m.empleado_id <> new.empleado_id then
      insert into personal.miembro_area (predio_id, area_id, empleado_id, es_responsable, desde, hasta)
      values (m.predio_id, m.area_id, m.empleado_id, false, new.desde, m.hasta);
    end if;
  end loop;
  return new;
end $$;
drop trigger if exists tg_miembro_area_validar on personal.miembro_area;
create trigger tg_miembro_area_validar before insert or update or delete on personal.miembro_area for each row execute function personal.validar_miembro_area();

-- PER-01: un área no se borra (sus tareas, turnos y miembros la nombran); se desactiva
create or replace function personal.proteger_area() returns trigger language plpgsql as $$
begin
  raise exception 'Las áreas no se borran: desactívela con activa = false';
end $$;
drop trigger if exists tg_area_responsabilidad_proteger on personal.area_responsabilidad;
create trigger tg_area_responsabilidad_proteger before delete on personal.area_responsabilidad for each row execute function personal.proteger_area();

commit;
