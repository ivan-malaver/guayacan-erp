-- GuayacanERP · Migración 079 · IA-04: recibir y seguir recomendaciones
-- Columnas motivo_descarte, tarea_id, decidida_por y decidida_en en ia.recomendacion; ia.decidir_recomendacion()
-- (persona; aceptar crea la tarea, descartar exige motivo) e ia.cerrar_recomendacion() (resultado); permiso
-- ia.decidir_recomendacion (administrador, familia).
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/079_ia04_recomendaciones.sql
\set ON_ERROR_STOP 1
begin;

alter table ia.recomendacion add column if not exists motivo_descarte text;
alter table ia.recomendacion add column if not exists tarea_id bigint;
alter table ia.recomendacion add column if not exists decidida_por bigint;
alter table ia.recomendacion add column if not exists decidida_en timestamptz;
alter table ia.recomendacion drop constraint if exists fk_recomendacion_tarea_id;
alter table ia.recomendacion add constraint fk_recomendacion_tarea_id foreign key (predio_id, tarea_id) references personal.tarea(predio_id, id);
create index if not exists ix_recomendacion_tarea_id on ia.recomendacion (tarea_id);
alter table ia.recomendacion drop constraint if exists fk_recomendacion_decidida_por;
alter table ia.recomendacion add constraint fk_recomendacion_decidida_por foreign key (decidida_por) references nucleo.usuario(id);
create index if not exists ix_recomendacion_decidida_por on ia.recomendacion (decidida_por);
comment on column ia.recomendacion.motivo_descarte is 'Por qué se descartó (el agente no la repite)';
comment on column ia.recomendacion.tarea_id is 'Tarea en que se volvió al aceptarla';
comment on column ia.recomendacion.decidida_por is 'Persona que la aceptó o descartó';
comment on column ia.recomendacion.decidida_en is 'Cuándo se decidió';
insert into nucleo.permiso (codigo, nombre, modulo) select 'ia.decidir_recomendacion', 'Aceptar o descartar recomendaciones de los agentes', 'ia'
where not exists (select 1 from nucleo.permiso where codigo = 'ia.decidir_recomendacion');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'ia.decidir_recomendacion'
where r.codigo in ('administrador', 'familia')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);

-- IA-04 paso 2: el agente propone; una persona acepta o descarta lo nuevo. Aceptada se vuelve una tarea (paso 3);
-- descartada exige motivo para que el agente no la repita (2a). Devuelve la tarea creada, o null si se descartó.
create or replace function ia.decidir_recomendacion(p_id bigint, p_aceptar boolean, p_motivo text) returns bigint
language plpgsql as $$
declare v ia.recomendacion; v_tarea bigint;
begin
  perform nucleo.exigir_persona('decidir una recomendación');
  select * into v from ia.recomendacion where id = p_id for update;
  if not found then raise exception 'No hay recomendación %', p_id; end if;
  if v.estado <> 'nueva' then raise exception 'La recomendación % ya está %', p_id, v.estado; end if;
  if not p_aceptar and nullif(btrim(p_motivo), '') is null then
    raise exception 'Para descartar la recomendación % escriba el motivo', p_id;
  end if;
  if p_aceptar then
    insert into personal.tarea (titulo, fecha, prioridad, origen, agente_id)
    values (left(v.titulo, 150), coalesce(v.fecha_limite, current_date), v.prioridad, 'agente', v.agente_id) returning id into v_tarea;
  end if;
  update ia.recomendacion set estado = case when p_aceptar then 'aceptada' else 'descartada' end, tarea_id = v_tarea,
         motivo_descarte = case when p_aceptar then null else p_motivo end, decidida_por = nucleo.usuario_actual(), decidida_en = now()
   where id = p_id;
  return v_tarea;
end $$;

-- IA-04 paso 3: al cerrar la aceptada se registra si dio resultado (aprendizaje del ciclo PHVA).
create or replace function ia.cerrar_recomendacion(p_id bigint, p_resultado text) returns void language plpgsql as $$
declare v_estado text;
begin
  perform nucleo.exigir_persona('cerrar una recomendación');
  select estado into v_estado from ia.recomendacion where id = p_id for update;
  if v_estado is null then raise exception 'No hay recomendación %', p_id; end if;
  if v_estado not in ('aceptada', 'en_ejecucion') then raise exception 'Solo se cierra una recomendación aceptada; la % está %', p_id, v_estado; end if;
  if nullif(btrim(p_resultado), '') is null then raise exception 'Para cerrar la recomendación % escriba si dio resultado', p_id; end if;
  update ia.recomendacion set estado = 'cumplida', resultado = p_resultado where id = p_id;
end $$;

commit;
