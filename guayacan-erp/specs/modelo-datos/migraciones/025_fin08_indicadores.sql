-- GuayacanERP · Migración 025 · FIN-08: calcular los indicadores y consultar el tablero
-- Permiso finanzas.calcular_indicadores para el administrador, el contador y la familia (la API lo exige en
-- POST /finanzas/indicadores/calcular/). Recalcular un periodo reemplaza sus valores en vez de duplicarlos
-- (decisión del usuario, 8 dic 2026).
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/025_fin08_indicadores.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo)
select 'finanzas.calcular_indicadores', 'Calcular los indicadores financieros', 'finanzas'
where not exists (select 1 from nucleo.permiso where codigo = 'finanzas.calcular_indicadores');

insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'finanzas.calcular_indicadores'
where r.codigo in ('administrador', 'contador', 'familia')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);

create or replace function finanzas.calcular_indicadores(p_desde date, p_hasta date) returns integer language plpgsql as $$
declare er jsonb := finanzas.estado_resultados(p_desde, p_hasta); bg jsonb := finanzas.balance_general(p_hasta);
        v_dias numeric := p_hasta - p_desde + 1; v jsonb; r record; v_meta numeric; v_n integer := 0; v_sem text;
        ing numeric; uo numeric; un numeric; mc numeric; intr numeric; tot_act numeric; pat numeric; pt numeric; ac numeric; pc numeric;
        kc numeric := nucleo.parametro_valor('costo_capital_anual_pct', p_hasta); tx numeric := nucleo.parametro_valor('tarifa_renta_pct', p_hasta);
begin
  ing := (er->>'ingresos_operacionales')::numeric; uo := (er->>'utilidad_operacional')::numeric; un := (er->>'utilidad_neta')::numeric;
  mc := (er->>'margen_contribucion')::numeric; intr := (er->>'intereses')::numeric;
  tot_act := (bg->>'activo_total')::numeric; pat := (bg->>'patrimonio')::numeric; pt := (bg->>'pasivo_total')::numeric;
  ac := (bg->>'activo_corriente')::numeric; pc := (bg->>'pasivo_corriente')::numeric;
  v := jsonb_build_object(
    'capital_trabajo', ac - pc,
    'razon_corriente', ac / nullif(pc, 0),
    'prueba_acida', (ac - (bg->>'inventarios')::numeric) / nullif(pc, 0),
    'endeudamiento', pt / nullif(tot_act, 0) * 100,
    'apalancamiento', tot_act / nullif(pat, 0),
    'cobertura_intereses', uo / nullif(intr, 0),
    'margen_bruto', (er->>'utilidad_bruta')::numeric / nullif(ing, 0) * 100,
    'margen_operacional', uo / nullif(ing, 0) * 100,
    'margen_neto', un / nullif(ing, 0) * 100,
    'ebitda', (er->>'ebitda')::numeric,
    'rsa', un / nullif(tot_act, 0) * 100,
    'rsp', un / nullif(pat, 0) * 100,
    'rotacion_activos', ing / nullif(tot_act, 0),
    'dias_cartera', (bg->>'deudores')::numeric / nullif(ing, 0) * v_dias,
    'dias_inventario', (bg->>'inventarios')::numeric / nullif((er->>'costo_ventas')::numeric, 0) * v_dias,
    'gpo', mc / nullif(uo, 0),
    'gpf', uo / nullif(uo - intr, 0),
    'gpt', mc / nullif(uo - intr, 0),
    'punto_equilibrio_pesos', (er->>'costos_gastos_fijos')::numeric / nullif(mc / nullif(ing, 0), 0),
    'margen_seguridad', (ing - (er->>'costos_gastos_fijos')::numeric / nullif(mc / nullif(ing, 0), 0)) / nullif(ing, 0) * 100,
    'eva', case when kc is not null then uo * (1 - coalesce(tx, 0) / 100) - (pat + (bg->>'obligaciones_financieras')::numeric) * kc / 100 * v_dias / 365 end,
    'altman_z2', 6.56 * (ac - pc) / nullif(tot_act, 0) + 3.26 * (bg->>'utilidades_retenidas')::numeric / nullif(tot_act, 0)
               + 6.72 * uo / nullif(tot_act, 0) + 1.05 * pat / nullif(pt, 0));
  -- Recalcular un periodo reemplaza sus valores (FIN-08): el tablero muestra uno por indicador
  delete from finanzas.valor_indicador where desde = p_desde and hasta = p_hasta and centro_costo_id is null;
  for r in select i.id, i.codigo, i.sentido from finanzas.indicador i where v ? i.codigo loop
    select o.meta into v_meta from estrategia.objetivo o where o.indicador_id = r.id order by o.fecha_meta desc nulls last limit 1;
    v_sem := case when v->>r.codigo is null then 'sin_dato' when v_meta is null then 'sin_meta'
                  when r.sentido = 'mayor_mejor' then case when (v->>r.codigo)::numeric >= v_meta then 'verde' when (v->>r.codigo)::numeric >= v_meta * 0.9 then 'amarillo' else 'rojo' end
                  when r.sentido = 'menor_mejor' then case when (v->>r.codigo)::numeric <= v_meta then 'verde' when (v->>r.codigo)::numeric <= v_meta * 1.1 then 'amarillo' else 'rojo' end
                  else 'sin_meta' end;
    insert into finanzas.valor_indicador (indicador_id, desde, hasta, valor, meta, semaforo)
    values (r.id, p_desde, p_hasta, round((v->>r.codigo)::numeric, 4), v_meta, v_sem);
    v_n := v_n + 1;
  end loop;
  return v_n;
end $$;

commit;
