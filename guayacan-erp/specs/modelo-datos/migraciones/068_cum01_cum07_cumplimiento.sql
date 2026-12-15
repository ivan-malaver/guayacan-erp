-- GuayacanERP · Migración 068 · CUM-01 a CUM-04 y CUM-07: cumplimiento
-- cumplimiento.validar_requisito() revisa la regla de evidencia; cumplimiento.avisar_no_cumple() avisa cuando un
-- requisito pasa a no cumple; cumplimiento.vigilar_granja_biosegura() alerta una vez por día; permisos
-- cumplimiento.gestionar_normas y gestionar_expedientes (administrador) y cumplimiento.evidenciar (administrador,
-- encargado).
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/068_cum01_cum07_cumplimiento.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo) select 'cumplimiento.gestionar_normas', 'Cargar normas y requisitos', 'cumplimiento'
where not exists (select 1 from nucleo.permiso where codigo = 'cumplimiento.gestionar_normas');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'cumplimiento.gestionar_normas'
where r.codigo in ('administrador')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);
insert into nucleo.permiso (codigo, nombre, modulo) select 'cumplimiento.gestionar_expedientes', 'Abrir y actualizar expedientes de cumplimiento', 'cumplimiento'
where not exists (select 1 from nucleo.permiso where codigo = 'cumplimiento.gestionar_expedientes');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'cumplimiento.gestionar_expedientes'
where r.codigo in ('administrador')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);
insert into nucleo.permiso (codigo, nombre, modulo) select 'cumplimiento.evidenciar', 'Evaluar requisitos y adjuntar evidencias', 'cumplimiento'
where not exists (select 1 from nucleo.permiso where codigo = 'cumplimiento.evidenciar');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'cumplimiento.evidenciar'
where r.codigo in ('administrador', 'encargado_finca')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);

-- CUM-01: la regla de evidencia es competencia:<código>, documento:<tipo> o registro:<esquema.tabla> existente. 2a: sin
-- regla, el requisito se evalúa con las evidencias cargadas a mano.
create or replace function cumplimiento.validar_requisito() returns trigger language plpgsql as $$
begin
  if new.regla_evidencia is not null and (new.regla_evidencia !~ '^(competencia|documento|registro):[a-z0-9_.]+$'
     or (new.regla_evidencia like 'registro:%' and to_regclass(split_part(new.regla_evidencia, ':', 2)) is null)) then
    raise exception 'La regla de evidencia % no es válida: use competencia:<código>, documento:<tipo> o registro:<esquema.tabla>',
      new.regla_evidencia;
  end if;
  return new;
end $$;
drop trigger if exists tg_requisito_validar on cumplimiento.requisito;
create trigger tg_requisito_validar before insert or update on cumplimiento.requisito for each row execute function cumplimiento.validar_requisito();

-- CUM-03 4a: cuando un requisito pasa a no cumple, aviso al administrador (sirve para la tarea diaria y para el botón).
create or replace function cumplimiento.avisar_no_cumple() returns trigger language plpgsql as $$
begin
  if new.estado = 'no_cumple' and old.estado <> 'no_cumple' then
    insert into nucleo.evento_salida (predio_id, tipo_evento, entidad, entidad_id, carga)
    select new.predio_id, 'cumplimiento.requisito_no_cumple', 'cumplimiento.evaluacion_requisito', new.id,
           jsonb_build_object('expediente_id', new.expediente_id, 'requisito', q.codigo, 'critico', q.critico)
    from cumplimiento.requisito q where q.id = new.requisito_id;
  end if;
  return null;
end $$;
drop trigger if exists tg_evaluacion_requisito_aviso on cumplimiento.evaluacion_requisito;
create trigger tg_evaluacion_requisito_aviso after update of estado on cumplimiento.evaluacion_requisito for each row execute function cumplimiento.avisar_no_cumple();

-- CUM-07 paso 2: la tarea diaria alerta al administrador, una vez por día, si hay 200 aves o más sin certificado.
create or replace function cumplimiento.vigilar_granja_biosegura() returns boolean language plpgsql as $$
declare v record;
begin
  select * into v from cumplimiento.v_granja_biosegura;
  if v.situacion not like 'alerta%' then return false; end if;
  insert into nucleo.evento_salida (predio_id, tipo_evento, entidad, entidad_id, carga)
  select nucleo.predio_actual(), 'cumplimiento.granja_biosegura_alerta', 'cumplimiento.norma', n.id,
         jsonb_build_object('aves', v.aves_postura_levante, 'umbral', v.umbral_obligatorio, 'expediente', v.estado_expediente)
  from cumplimiento.norma n where n.codigo = 'ICA_GAB'
    and not exists (select 1 from nucleo.evento_salida e where e.tipo_evento = 'cumplimiento.granja_biosegura_alerta'
                    and e.creado_en::date = current_date);
  return true;
end $$;

commit;
