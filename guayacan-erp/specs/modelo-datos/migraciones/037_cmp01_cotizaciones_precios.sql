-- GuayacanERP · Migración 037 · CMP-01: registrar cotizaciones y precios de mercado
-- compras.registrar_precios (administrador) para escribir cotizaciones y precios de mercado. La base valida
-- proveedor, precio y vigencia, y exige el enlace de la fuente a lo que viene de la web o de un agente. Vista
-- compras.v_comparacion_precios: mejor cotización vigente frente al último precio de mercado.
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/037_cmp01_cotizaciones_precios.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo) select 'compras.registrar_precios', 'Registrar cotizaciones y precios de mercado', 'compras'
where not exists (select 1 from nucleo.permiso where codigo = 'compras.registrar_precios');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'compras.registrar_precios'
where r.codigo in ('administrador')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);

-- CMP-01: una cotización es de un proveedor registrado o con nombre, con precio y vigencia coherentes; lo que carga un
-- agente lleva el enlace de donde lo sacó (RQ-23: propone con evidencia y no inventa precios, 2a)
create or replace function compras.validar_precio_referencia() returns trigger language plpgsql as $$
declare v_web boolean := nucleo.agente_actual() is not null;
begin
  if tg_table_name = 'cotizacion_proveedor' then
    if new.proveedor_id is null and coalesce(btrim(new.nombre_proveedor), '') = '' then
      raise exception 'La cotización indica el proveedor registrado o su nombre';
    end if;
    if new.vigente_hasta < new.fecha then raise exception 'La cotización no puede vencer antes de su fecha'; end if;
    if new.precio_unitario <= 0 then raise exception 'El precio cotizado debe ser positivo'; end if;
    v_web := v_web or new.fuente in ('web', 'agente');
  elsif new.precio_promedio <= 0 or new.precio_minimo > new.precio_promedio or new.precio_promedio > new.precio_maximo then
    raise exception 'El precio de mercado debe ser positivo y quedar entre el mínimo y el máximo';
  end if;
  if v_web and coalesce(btrim(new.fuente_url), '') = '' then
    raise exception 'Un precio tomado de la web o cargado por un agente lleva el enlace de su fuente';
  end if;
  return new;
end $$;
drop trigger if exists tg_cotizacion_validar on compras.cotizacion_proveedor;
create trigger tg_cotizacion_validar before insert or update on compras.cotizacion_proveedor for each row execute function compras.validar_precio_referencia();
drop trigger if exists tg_precio_mercado_validar on compras.precio_mercado;
create trigger tg_precio_mercado_validar before insert or update on compras.precio_mercado for each row execute function compras.validar_precio_referencia();

-- CMP-01 paso 3: comparación por producto entre la mejor cotización vigente y el último precio de referencia del mercado
create or replace view compras.v_comparacion_precios with (security_invoker = true) as
select p.predio_id, p.id as producto_id, p.sku, p.nombre as producto,
       c.cotizaciones_vigentes, c.mejor_precio, c.mejor_proveedor,
       m.mercado, m.fecha as fecha_mercado, m.precio_promedio as precio_mercado,
       round(100 * (c.mejor_precio - m.precio_promedio) / nullif(m.precio_promedio, 0), 1) as diferencia_pct
from inventario.producto p
left join lateral (
  select count(*) over () as cotizaciones_vigentes, cp.precio_unitario as mejor_precio,
         coalesce(t.razon_social, btrim(t.nombres || ' ' || coalesce(t.apellidos, '')), cp.nombre_proveedor) as mejor_proveedor
  from compras.cotizacion_proveedor cp
  left join terceros.proveedor pr on pr.id = cp.proveedor_id
  left join terceros.tercero t on t.id = pr.tercero_id
  where cp.producto_id = p.id and cp.fecha <= current_date and (cp.vigente_hasta is null or cp.vigente_hasta >= current_date)
  order by cp.precio_unitario, cp.fecha desc limit 1) c on true
left join lateral (
  select pm.mercado, pm.fecha, pm.precio_promedio from compras.precio_mercado pm
  where pm.producto_id = p.id order by pm.fecha desc, pm.id desc limit 1) m on true
where c.mejor_precio is not null or m.precio_promedio is not null;
comment on view compras.v_comparacion_precios is 'CMP-01: por producto, la mejor cotización vigente frente al último precio de mercado y su diferencia en porcentaje';
grant select on compras.v_comparacion_precios to guayacan_app;

commit;
