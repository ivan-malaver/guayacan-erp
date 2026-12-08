-- GuayacanERP · Migración 023 · FIN-04: cerrar el periodo contable
-- Un periodo nace abierto y, cerrado, no se reabre. Cerrar exige una persona, ningún comprobante en borrador del mes y el
-- balance cuadrado; al cerrar se congelan el estado de resultados (costeo variable) y el balance en
-- finanzas.estado_financiero, que ya no se edita ni se borra. Permiso finanzas.cerrar_periodo para el contador y el
-- administrador (la API lo exige). Decisiones del usuario (7 dic 2026).
-- Para bases cargadas con esquema_postgresql.sql y datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/023_fin04_cerrar_periodo.sql
\set ON_ERROR_STOP 1
begin;

-- FIN-04: cerrar el mes. Sin borradores y con el balance cuadrado; al cerrar se congelan el estado de resultados y el
-- balance en finanzas.estado_financiero. Cerrado no se reabre: las correcciones van como nota en un mes abierto.
create or replace function finanzas.proteger_periodo() returns trigger language plpgsql as $$
declare v_desde date; v_hasta date; v_borradores text; v_bg jsonb;
begin
  if tg_op = 'INSERT' then
    if new.estado <> 'abierto' then raise exception 'Un periodo contable nace abierto'; end if;
    return new;
  end if;
  if old.estado = 'cerrado' then raise exception 'El periodo %-% está cerrado: no se reabre ni se modifica', old.anio, old.mes; end if;
  if new.estado = 'cerrado' then
    perform nucleo.exigir_persona('cerrar el periodo contable');
    v_desde := make_date(new.anio, new.mes, 1); v_hasta := (v_desde + interval '1 month - 1 day')::date;
    select string_agg(numero, ', ' order by numero) into v_borradores from finanzas.comprobante
    where predio_id = new.predio_id and estado = 'borrador' and fecha between v_desde and v_hasta;
    if v_borradores is not null then
      raise exception 'No se cierra %-%: hay comprobantes en borrador: %', new.anio, new.mes, v_borradores;
    end if;
    v_bg := finanzas.balance_general(v_hasta);
    if not (v_bg->>'cuadra')::boolean then
      raise exception 'No se cierra %-%: el balance no cuadra (activo %, pasivo + patrimonio %)', new.anio, new.mes,
        v_bg->>'activo_total', (v_bg->>'pasivo_total')::numeric + (v_bg->>'patrimonio')::numeric;
    end if;
    insert into finanzas.estado_financiero (predio_id, tipo, desde, hasta, datos, generado_por) values
      (new.predio_id, 'resultados_variable', v_desde, v_hasta, finanzas.estado_resultados(v_desde, v_hasta), nucleo.usuario_actual()),
      (new.predio_id, 'balance_general', v_desde, v_hasta, v_bg, nucleo.usuario_actual());
    new.cerrado_en := now(); new.cerrado_por := nucleo.usuario_actual();
  end if;
  return new;
end $$;

drop trigger if exists tg_periodo_contable_proteger on finanzas.periodo_contable;
drop trigger if exists tg_estado_financiero_inmutable on finanzas.estado_financiero;
create trigger tg_periodo_contable_proteger before insert or update on finanzas.periodo_contable for each row execute function finanzas.proteger_periodo();
create trigger tg_estado_financiero_inmutable before update or delete on finanzas.estado_financiero for each row execute function nucleo.impedir_cambio();

insert into nucleo.permiso (codigo, nombre, modulo)
select 'finanzas.cerrar_periodo', 'Cerrar el periodo contable', 'finanzas'
where not exists (select 1 from nucleo.permiso where codigo = 'finanzas.cerrar_periodo');

insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'finanzas.cerrar_periodo'
where r.codigo in ('administrador', 'contador')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);

commit;
