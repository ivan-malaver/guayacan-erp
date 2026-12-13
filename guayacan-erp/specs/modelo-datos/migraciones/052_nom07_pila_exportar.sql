-- GuayacanERP · Migración 052 · NOM-07: generar la PILA y exportar al contador
-- Permiso nomina.exportar (solo contador) y tarifas de aportes del empleador en parámetros (confirmar con el
-- contador). nomina.aportes() arma el resumen de aportes por trabajador; nomina.registrar_descarga() exige el periodo
-- cerrado y registra cada descarga. Decisiones del usuario: resumen CSV en vez del TXT oficial, exportación csv y
-- excel.
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/052_nom07_pila_exportar.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.parametro (clave, valor, tipo_dato, vigente_desde, descripcion)
select 'aporte_salud_empleador_pct', '8.5', 'porcentaje', '2026-01-01', 'Aporte del empleador a salud (exonerados por el art. 114-1 ET: 0; confirmar con el contador)'
where not exists (select 1 from nucleo.parametro where clave = 'aporte_salud_empleador_pct' and predio_id is null);
insert into nucleo.parametro (clave, valor, tipo_dato, vigente_desde, descripcion)
select 'aporte_pension_empleador_pct', '12', 'porcentaje', '2026-01-01', 'Aporte del empleador a pensión'
where not exists (select 1 from nucleo.parametro where clave = 'aporte_pension_empleador_pct' and predio_id is null);
insert into nucleo.parametro (clave, valor, tipo_dato, vigente_desde, descripcion)
select 'aporte_arl_pct', '0.522', 'porcentaje', '2026-01-01', 'Aporte a riesgos laborales, clase de riesgo I (confirmar la clase con la ARL)'
where not exists (select 1 from nucleo.parametro where clave = 'aporte_arl_pct' and predio_id is null);
insert into nucleo.parametro (clave, valor, tipo_dato, vigente_desde, descripcion)
select 'aporte_caja_pct', '4', 'porcentaje', '2026-01-01', 'Aporte a la caja de compensación familiar'
where not exists (select 1 from nucleo.parametro where clave = 'aporte_caja_pct' and predio_id is null);
insert into nucleo.parametro (clave, valor, tipo_dato, vigente_desde, descripcion)
select 'aporte_sena_pct', '2', 'porcentaje', '2026-01-01', 'Aporte al SENA (exonerados por el art. 114-1 ET: 0; confirmar con el contador)'
where not exists (select 1 from nucleo.parametro where clave = 'aporte_sena_pct' and predio_id is null);
insert into nucleo.parametro (clave, valor, tipo_dato, vigente_desde, descripcion)
select 'aporte_icbf_pct', '3', 'porcentaje', '2026-01-01', 'Aporte al ICBF (exonerados por el art. 114-1 ET: 0; confirmar con el contador)'
where not exists (select 1 from nucleo.parametro where clave = 'aporte_icbf_pct' and predio_id is null);
insert into nucleo.permiso (codigo, nombre, modulo) select 'nomina.exportar', 'Generar la PILA y exportar la nómina', 'nomina'
where not exists (select 1 from nucleo.permiso where codigo = 'nomina.exportar');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'nomina.exportar'
where r.codigo in ('contador')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);


-- NOM-07: aportes a seguridad social de cada trabajador del periodo (resumen para el operador de la PILA), con las tarifas
-- de nucleo.parametro vigentes al cierre. IBC = devengado que constituye salario (como en nomina.liquidar); días = los del
-- salario o de los jornales, hasta 30. Lo del trabajador sale de su liquidación; lo del empleador se calcula aquí.
-- shortcut: sin exoneración del art. 114-1 ET, sin clase de riesgo ARL por trabajador, sin topes de IBC (1 y 25 SMMLV) ni
-- archivo TXT de la Resolución 2388; agregarlos cuando el contador valide el archivo con su operador de PILA
create or replace function nomina.aportes(p_periodo bigint) returns table (
  empleado_id bigint, tipo_documento text, numero_documento text, trabajador text, dias numeric, ibc numeric,
  salud_trabajador numeric, pension_trabajador numeric, salud_empleador numeric, pension_empleador numeric,
  arl numeric, caja numeric, sena numeric, icbf numeric, total numeric) language sql stable as $$
  with base as (
    select l.empleado_id, t.tipo_documento, t.numero_documento::text numero_documento,
           trim(coalesce(t.nombres, '') || ' ' || coalesce(t.apellidos, '')) trabajador, p.hasta,
           least(coalesce(sum(d.cantidad) filter (where c.codigo in ('SALARIO', 'JORNAL')), 0), 30) dias,
           coalesce(sum(d.valor) filter (where c.tipo = 'devengado' and c.constitutivo_salario), 0) ibc,
           coalesce(sum(d.valor) filter (where c.codigo = 'SALUD_EMP'), 0) salud_t,
           coalesce(sum(d.valor) filter (where c.codigo = 'PENSION_EMP'), 0) pension_t
    from nomina.liquidacion l
    join nomina.periodo_nomina p on p.id = l.periodo_id
    join terceros.empleado e on e.id = l.empleado_id
    join terceros.tercero t on t.id = e.tercero_id
    join nomina.liquidacion_detalle d on d.liquidacion_id = l.id
    join nomina.concepto_nomina c on c.id = d.concepto_id
    where l.periodo_id = p_periodo
    group by l.empleado_id, t.tipo_documento, t.numero_documento, t.nombres, t.apellidos, p.hasta)
  select b.empleado_id, b.tipo_documento, b.numero_documento, b.trabajador, b.dias, b.ibc, b.salud_t, b.pension_t,
         a.salud, a.pension, a.arl, a.caja, a.sena, a.icbf,
         b.salud_t + b.pension_t + a.salud + a.pension + a.arl + a.caja + a.sena + a.icbf
  from base b cross join lateral (select
    round(b.ibc * coalesce(nucleo.parametro_valor('aporte_salud_empleador_pct', b.hasta), 0) / 100, 0) salud,
    round(b.ibc * coalesce(nucleo.parametro_valor('aporte_pension_empleador_pct', b.hasta), 0) / 100, 0) pension,
    round(b.ibc * coalesce(nucleo.parametro_valor('aporte_arl_pct', b.hasta), 0) / 100, 0) arl,
    round(b.ibc * coalesce(nucleo.parametro_valor('aporte_caja_pct', b.hasta), 0) / 100, 0) caja,
    round(b.ibc * coalesce(nucleo.parametro_valor('aporte_sena_pct', b.hasta), 0) / 100, 0) sena,
    round(b.ibc * coalesce(nucleo.parametro_valor('aporte_icbf_pct', b.hasta), 0) / 100, 0) icbf) a
  order by b.trabajador $$;
comment on function nomina.aportes(bigint) is 'NOM-07: aportes del trabajador y del empleador por trabajador del periodo (resumen para la PILA)';

-- NOM-07: la PILA y la exportación salen solo del periodo cerrado, y cada descarga queda registrada con quién la hizo
-- (planilla_pila o exportacion_nomina). Una persona, nunca un agente.
-- shortcut: el archivo se genera al vuelo y archivo_url guarda la ruta de descarga; guardarlo cuando haya almacenamiento de archivos
create or replace function nomina.registrar_descarga(p_periodo bigint, p_formato text, p_url text) returns bigint language plpgsql as $$
declare v_p nomina.periodo_nomina; v_id bigint;
begin
  perform nucleo.exigir_persona('descargar la nómina');
  select * into v_p from nomina.periodo_nomina where id = p_periodo;
  if v_p.estado is distinct from 'cerrado' then
    raise exception 'El periodo % está %: la PILA y la exportación salen del periodo cerrado (NOM-05)', v_p.codigo, v_p.estado;
  end if;
  if p_formato = 'pila' then
    insert into nomina.planilla_pila (periodo_id, archivo_url) values (p_periodo, p_url) returning id into v_id;
  else
    insert into nomina.exportacion_nomina (periodo_id, formato, archivo_url, generado_por)
    values (p_periodo, p_formato, p_url, nucleo.usuario_actual()) returning id into v_id;
  end if;
  return v_id;
end $$;
comment on function nomina.registrar_descarga(bigint, text, text) is 'NOM-07: exige el periodo cerrado y registra la descarga de la PILA o de la exportación';

commit;
