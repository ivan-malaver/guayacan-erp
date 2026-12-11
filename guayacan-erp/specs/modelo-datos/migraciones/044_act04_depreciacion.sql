-- GuayacanERP · Migración 044 · ACT-04: depreciar los activos del mes
-- activos.depreciar (administrador, contador). activos.depreciar_y_registrar() deprecia el mes y deja el comprobante
-- 5160 contra 1592 en borrador para que una persona lo contabilice (FIN-02). La tarea mensual pasa a usarla.
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/044_act04_depreciacion.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo) select 'activos.depreciar', 'Depreciar los activos del mes', 'activos'
where not exists (select 1 from nucleo.permiso where codigo = 'activos.depreciar');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'activos.depreciar'
where r.codigo in ('administrador', 'contador')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);


-- ACT-04: deprecia el mes (activos.depreciar_mes(); 1a no repite) y arma el comprobante en borrador con el gasto 5160
-- por centro de costo contra la depreciación acumulada 1592; lo contabiliza una persona (FIN-02). Si después entra un
-- activo del mismo mes, su depreciación va en otro comprobante (DEP-AAAAMM-2). Devuelve el comprobante o null.
create or replace function activos.depreciar_y_registrar(p_mes date) returns bigint language plpgsql as $$
declare v_mes date := date_trunc('month', p_mes)::date; v_total numeric; v_comp bigint; v_n integer;
begin
  perform activos.depreciar_mes(v_mes);
  select sum(valor) into v_total from activos.depreciacion where mes = v_mes and comprobante_id is null;
  if coalesce(v_total, 0) = 0 then return null; end if;
  select count(*) + 1 into v_n from finanzas.comprobante where tipo = 'ajuste' and origen_tabla = 'activos.depreciacion'
    and numero like 'DEP-' || to_char(v_mes, 'YYYYMM') || '%';
  insert into finanzas.comprobante (tipo, numero, fecha, descripcion, origen_tabla)
  values ('ajuste', 'DEP-' || to_char(v_mes, 'YYYYMM') || case when v_n > 1 then '-' || v_n else '' end,
          (v_mes + interval '1 month - 1 day')::date, 'Depreciación de activos de ' || to_char(v_mes, 'MM/YYYY'), 'activos.depreciacion')
  returning id into v_comp;
  insert into finanzas.movimiento_contable (comprobante_id, cuenta_id, centro_costo_id, debito, detalle)
  select v_comp, (select id from finanzas.cuenta_contable where codigo = '5160'), a.centro_costo_id, sum(d.valor), 'Gasto de depreciación'
  from activos.depreciacion d join activos.activo a on a.id = d.activo_id
  where d.mes = v_mes and d.comprobante_id is null group by a.centro_costo_id;
  insert into finanzas.movimiento_contable (comprobante_id, cuenta_id, credito, detalle)
  values (v_comp, (select id from finanzas.cuenta_contable where codigo = '1592'), v_total, 'Depreciación acumulada');
  update activos.depreciacion set comprobante_id = v_comp where mes = v_mes and comprobante_id is null;
  return v_comp;
end $$;
comment on function activos.depreciar_y_registrar(date) is 'ACT-04: deprecia el mes y deja el comprobante 5160 contra 1592 en borrador para que una persona lo contabilice';

commit;
