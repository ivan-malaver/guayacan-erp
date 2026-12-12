-- GuayacanERP · Migración 047 · NOM-04: liquidar la nómina
-- nomina.liquidar (administrador, contador). nomina.causar() deja la causación en un comprobante en borrador (5105
-- contra 2370, 2505 y 2510) para contabilizarlo antes del cierre; liquidar otra vez lo reemplaza, salvo que ya esté
-- contabilizado.
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/047_nom04_liquidar.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo) select 'nomina.liquidar', 'Liquidar la nómina y su causación', 'nomina'
where not exists (select 1 from nucleo.permiso where codigo = 'nomina.liquidar');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'nomina.liquidar'
where r.codigo in ('administrador', 'contador')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);


-- NOM-04: la causación de la nómina liquidada queda en un comprobante en borrador que el contador contabiliza (FIN-02)
-- antes del cierre (NOM-05): gasto de personal 5105 (devengado y provisiones) contra retenciones y aportes 2370,
-- salarios por pagar 2505 y prestaciones 2510. Liquidar otra vez (1a) reemplaza el borrador; si ya está contabilizado,
-- primero se anula (FIN-03).
-- shortcut: todas las prestaciones van a 2510; separar intereses (2515), prima (2520) y vacaciones (2525) cuando el contador lo pida
create or replace function nomina.causar(p_periodo bigint) returns bigint language plpgsql as $$
declare v_p nomina.periodo_nomina; v_estado text; v_comp bigint; v_dev numeric; v_ded numeric; v_neto numeric; v_prov numeric; v_n integer;
begin
  select * into v_p from nomina.periodo_nomina where id = p_periodo for update;
  if v_p.comprobante_id is not null then
    select estado into v_estado from finanzas.comprobante where id = v_p.comprobante_id;
    if v_estado = 'contabilizado' then
      raise exception 'La causación de % ya está contabilizada: anúlela (FIN-03) para liquidar de nuevo', v_p.codigo;
    end if;
    update nomina.periodo_nomina set comprobante_id = null where id = p_periodo;
    if v_estado = 'borrador' then
      delete from finanzas.movimiento_contable where comprobante_id = v_p.comprobante_id;
      delete from finanzas.comprobante where id = v_p.comprobante_id;
    end if;
  end if;
  select coalesce(sum(total_devengado), 0), coalesce(sum(total_deducciones), 0), coalesce(sum(neto), 0) into v_dev, v_ded, v_neto
  from nomina.liquidacion where periodo_id = p_periodo;
  select coalesce(sum(valor), 0) into v_prov from nomina.provision_prestacion where periodo_id = p_periodo;
  if v_dev = 0 then return null; end if;
  select count(*) into v_n from finanzas.comprobante where tipo = 'nomina' and numero like 'NOM-' || v_p.codigo || '%';
  insert into finanzas.comprobante (tipo, numero, fecha, descripcion, origen_tabla, origen_id)
  values ('nomina', left('NOM-' || v_p.codigo || case when v_n > 0 then '-' || (v_n + 1) else '' end, 20), v_p.hasta,
          'Causación de la nómina ' || v_p.codigo, 'nomina.periodo_nomina', p_periodo)
  returning id into v_comp;
  insert into finanzas.movimiento_contable (comprobante_id, cuenta_id, debito, credito, detalle)
  select v_comp, c.id, x.debito, x.credito, x.detalle
  from (values ('5105', v_dev + v_prov, 0::numeric, 'Devengado y prestaciones'), ('2370', 0, v_ded, 'Aportes y descuentos del trabajador'),
               ('2505', 0, v_neto, 'Neto por pagar'), ('2510', 0, v_prov, 'Provisión de prestaciones')) x(cuenta, debito, credito, detalle)
  join finanzas.cuenta_contable c on c.codigo = x.cuenta
  where x.debito + x.credito > 0;
  update nomina.periodo_nomina set comprobante_id = v_comp where id = p_periodo;
  return v_comp;
end $$;
comment on function nomina.causar(bigint) is 'NOM-04: comprobante de causación de la nómina en borrador (5105 contra 2370, 2505 y 2510); lo contabiliza una persona';

commit;
