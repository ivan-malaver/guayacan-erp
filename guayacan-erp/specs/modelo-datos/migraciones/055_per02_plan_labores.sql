-- GuayacanERP · Migración 055 · PER-02: definir el plan de labores
-- Permiso personal.definir_plan (administrador y encargado de finca). Columna plantilla_tarea.fecha_unica: la plantilla
-- única crea su tarea ese día (personal.generar_tareas_del_dia). personal.validar_plantilla(): la semanal necesita sus
-- días, la única su fecha, la que paga jornal o destajo su valor (y el destajo su unidad), y los pasos son una lista de
-- textos. Decisiones del usuario: escriben el encargado y el administrador; fecha_unica en vez de quitar «única».
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/055_per02_plan_labores.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo) select 'personal.definir_plan', 'Definir el plan de labores (plantillas de tarea)', 'personal'
where not exists (select 1 from nucleo.permiso where codigo = 'personal.definir_plan');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'personal.definir_plan'
where r.codigo in ('administrador', 'encargado_finca')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);
alter table personal.plantilla_tarea add column if not exists fecha_unica date;
comment on column personal.plantilla_tarea.fecha_unica is 'Día de la tarea cuando la recurrencia es única';

-- PER-02: una plantilla que la generación diaria y la prenómina puedan usar sin adivinar. La semanal dice sus días, la
-- única su fecha, la que paga jornal o destajo su valor (y el destajo su unidad), y los pasos son una lista de textos
create or replace function personal.validar_plantilla() returns trigger language plpgsql as $$
begin
  if new.recurrencia = 'semanal' and (coalesce(cardinality(new.dias_semana), 0) = 0
                                      or exists (select 1 from unnest(new.dias_semana) d where d is null or d not between 1 and 7)) then
    raise exception 'Una plantilla semanal necesita sus días: 1 (lunes) a 7 (domingo)';
  end if;
  if new.recurrencia = 'unica' and new.fecha_unica is null then
    raise exception 'Una plantilla única necesita la fecha de la tarea (fecha_unica)';
  end if;
  if new.forma_pago in ('jornal', 'destajo') and coalesce(new.valor_unitario, 0) <= 0 then
    raise exception 'Una plantilla que paga % necesita el valor unitario', new.forma_pago;
  end if;
  if new.forma_pago = 'destajo' and nullif(trim(new.unidad_destajo), '') is null then
    raise exception 'Una plantilla a destajo necesita la unidad que se paga (kg, racimo, planta...)';
  end if;
  if new.pasos is not null and (jsonb_typeof(new.pasos) <> 'array'
                                or exists (select 1 from jsonb_array_elements(new.pasos) p where jsonb_typeof(p) <> 'string')) then
    raise exception 'Los pasos son una lista de textos, ej. ["Desinfectar botas", "Recoger y contar"]';
  end if;
  return new;
end $$;
drop trigger if exists tg_plantilla_tarea_validar on personal.plantilla_tarea;
create trigger tg_plantilla_tarea_validar before insert or update on personal.plantilla_tarea for each row execute function personal.validar_plantilla();

create or replace function personal.generar_tareas_del_dia(p_fecha date default current_date) returns integer language plpgsql as $$
declare v_n integer := 0; r record; v_tarea bigint;
begin
  for r in select * from personal.plantilla_tarea p where p.activa and (
             p.recurrencia = 'diaria'
          or (p.recurrencia = 'semanal' and extract(isodow from p_fecha)::smallint = any(p.dias_semana))
          or (p.recurrencia = 'mensual' and extract(day from p_fecha) = 1)
          or (p.recurrencia = 'unica' and p.fecha_unica = p_fecha))
          and not exists (select 1 from personal.tarea t where t.plantilla_tarea_id = p.id and t.fecha = p_fecha) loop
    insert into personal.tarea (plantilla_tarea_id, titulo, proceso, fecha, hora_limite, prioridad, zona_id, origen)
    values (r.id, r.nombre, r.proceso, p_fecha, case when r.hora_limite is not null then (p_fecha + r.hora_limite)::timestamptz end,
            r.prioridad, r.zona_id, 'plan') returning id into v_tarea;
    insert into personal.paso_tarea (tarea_id, orden, descripcion)
    select v_tarea, x.ord::smallint, x.paso #>> '{}' from jsonb_array_elements(coalesce(r.pasos, '[]')) with ordinality x(paso, ord);
    v_n := v_n + 1;
  end loop;
  return v_n;
end $$;

commit;
