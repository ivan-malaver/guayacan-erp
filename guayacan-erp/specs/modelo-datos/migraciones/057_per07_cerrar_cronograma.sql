-- GuayacanERP · Migración 057 · PER-07: cerrar el cronograma
-- personal.publicar_cronograma() solo deja cerrar un cronograma publicado (POST /cronogramas/{id}/cerrar/); cerrado
-- ya no cambia.
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/057_per07_cerrar_cronograma.sql
\set ON_ERROR_STOP 1
begin;

create or replace function personal.publicar_cronograma() returns trigger language plpgsql as $$
declare v_max numeric; v_extra numeric; r record; v_hueco record;
begin
  if old.estado = 'cerrado' then raise exception 'El cronograma % está cerrado', old.nombre; end if;
  if new.estado = 'cerrado' and old.estado <> 'publicado' then
    raise exception 'El cronograma % está %: solo se cierra uno publicado', old.nombre, old.estado;
  end if;
  if new.estado = 'publicado' and old.estado = 'borrador' then
    perform nucleo.exigir_persona('publicar cronogramas');
    v_max := coalesce(nucleo.parametro_valor('jornada_maxima_semanal_horas', new.desde), 42);
    v_extra := coalesce(nucleo.parametro_valor('horas_extra_max_semana', new.desde), 12);
    for r in select t.empleado_id, date_trunc('week', t.fecha)::date semana, sum(t.horas) horas
             from personal.turno t where t.cronograma_id = new.id group by 1, 2 having sum(t.horas) > v_max + v_extra loop
      raise exception 'El trabajador % tendría % horas la semana del % (máximo % + % extra)', r.empleado_id, r.horas, r.semana, v_max, v_extra;
    end loop;
    for r in select t.empleado_id, d::date dia from personal.turno t, generate_series(new.desde, new.hasta - 6, interval '1 day') d
             where t.cronograma_id = new.id and t.tipo <> 'descanso' and t.fecha between d::date and d::date + 6
             group by 1, 2 having count(distinct t.fecha) = 7 loop
      raise exception 'El trabajador % no tendría día de descanso en los 7 días desde el %', r.empleado_id, r.dia;
    end loop;
    select * into v_hueco from personal.huecos_cobertura(new.id) limit 1;
    if v_hueco.fecha is not null and not new.permitir_huecos then
      raise exception 'Falta cobertura: el % a las % hay % de % personas requeridas', v_hueco.fecha, v_hueco.hora, v_hueco.programadas, v_hueco.requeridas;
    end if;
    new.publicado_por := nucleo.usuario_actual(); new.publicado_en := now();
  end if;
  return new;
end $$;

commit;
