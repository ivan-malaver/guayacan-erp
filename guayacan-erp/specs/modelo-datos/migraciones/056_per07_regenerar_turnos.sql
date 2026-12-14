-- GuayacanERP · Migración 056 · PER-07: generar los turnos otra vez no falla
-- personal.generar_turnos() salta los turnos que ya existen (misma persona, día y hora de entrada). Antes el trigger
-- personal.validar_turno() los rechazaba como cruce antes de llegar al on conflict do nothing, y generar dos veces el
-- mismo cronograma respondía 422.
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/056_per07_regenerar_turnos.sql
\set ON_ERROR_STOP 1
begin;

create or replace function personal.generar_turnos(p_cronograma bigint) returns integer language plpgsql as $$
declare c personal.cronograma; a record; d date; v_dia smallint; det record; v_n integer := 0; v_k integer;
begin
  select * into c from personal.cronograma where id = p_cronograma;
  if c.estado <> 'borrador' then raise exception 'El cronograma % está %: los turnos se generan en borrador', c.nombre, c.estado; end if;
  for a in select ap.*, p.tipo as tipo_patron, p.ciclo_dias from personal.asignacion_patron ap join personal.patron_turno p on p.id = ap.patron_id
           where ap.cronograma_id = p_cronograma and p.tipo <> 'flexible' loop
    d := c.desde;
    while d <= c.hasta loop
      v_dia := case when a.tipo_patron = 'semanal' then extract(isodow from d)::smallint
                    else (((d - c.desde) + a.desfase_dias) % a.ciclo_dias + 1)::smallint end;
      for det in select * from personal.patron_turno_detalle where patron_id = a.patron_id and dia_ciclo = v_dia loop
        if det.tipo <> 'descanso' and exists (select 1 from personal.ausencia x where x.empleado_id = a.empleado_id and d between x.desde and x.hasta) then
          continue;
        end if;
        -- PER-07: generar otra vez salta lo ya creado (validar_turno lo rechazaría como cruce antes del on conflict)
        if exists (select 1 from personal.turno t where t.empleado_id = a.empleado_id and t.fecha = d
                   and t.hora_inicio = coalesce(det.hora_inicio, '00:00')) then
          continue;
        end if;
        insert into personal.turno (empleado_id, fecha, hora_inicio, hora_fin, tipo, area_id, cronograma_id)
        values (a.empleado_id, d, coalesce(det.hora_inicio, '00:00'), coalesce(det.hora_fin, '00:00'), det.tipo, c.area_id, c.id)
        on conflict do nothing;
        get diagnostics v_k = row_count; v_n := v_n + v_k;
      end loop;
      d := d + 1;
    end loop;
  end loop;
  return v_n;
end $$;
comment on function personal.generar_turnos(bigint) is 'Arma los turnos del cronograma desde los patrones (semanal: días y horas elegidos; cíclico: rotación 24/7 con desfase por persona). Después se ajustan a mano';

commit;
