-- GuayacanERP · Migración 039 · CMP-03: recibir una compra en bodega
-- compras.recibir_compra (administrador, encargado, operario). compras.recibir_linea() crea el lote con el costo
-- pactado (INV-02 hace código, vencimiento, kardex y etiqueta) sin pasar de lo pedido; compras.rechazar_linea()
-- rechaza con observación (1b); la orden queda parcial o recibida.
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/039_cmp03_recibir_compra.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo) select 'compras.recibir_compra', 'Recibir compras en bodega', 'compras'
where not exists (select 1 from nucleo.permiso where codigo = 'compras.recibir_compra');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'compras.recibir_compra'
where r.codigo in ('administrador', 'encargado_finca', 'operario_granja')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);
alter table compras.orden_compra_detalle add column if not exists rechazada boolean not null default false;
alter table compras.orden_compra_detalle add column if not exists observacion_recepcion text;
comment on column compras.orden_compra_detalle.rechazada is 'La línea llegó en mal estado y no se recibe (CMP-03 1b)';
comment on column compras.orden_compra_detalle.observacion_recepcion is 'Qué llegó mal, cuando la línea se rechaza';


-- CMP-03: recibir una orden aprobada (o parcial) línea por línea. Cada recepción crea un lote con el costo pactado
-- (INV-02 hace el código, el vencimiento, el kardex y la etiqueta); no se recibe más de lo pedido. Una línea en mal
-- estado se rechaza con observación (1b). La orden queda recibida cuando cada línea está completa o rechazada (1a).
create or replace function compras.estado_recepcion(p_orden bigint) returns void language plpgsql as $$
begin
  perform set_config('guayacan.recibiendo_compra', 'si', true);
  update compras.orden_compra set estado = case
      when not exists (select 1 from compras.orden_compra_detalle where orden_compra_id = p_orden
                       and not rechazada and cantidad_recibida < cantidad) then 'recibida' else 'parcial' end
  where id = p_orden;
  perform set_config('guayacan.recibiendo_compra', 'no', true);
end $$;

create or replace function compras.recibir_linea(p_linea bigint, p_cantidad numeric, p_bodega bigint, p_fecha_produccion date default null)
returns bigint language plpgsql as $$
declare d compras.orden_compra_detalle; o compras.orden_compra; v_lote bigint;
begin
  select * into d from compras.orden_compra_detalle where id = p_linea for update;
  if not found then raise exception 'La línea % no existe', p_linea; end if;
  select * into o from compras.orden_compra where id = d.orden_compra_id for update;
  if o.estado not in ('aprobada', 'parcial') then raise exception 'La orden % está %: se recibe aprobada o parcial', o.numero, o.estado; end if;
  if d.rechazada then raise exception 'La línea % fue rechazada', p_linea; end if;
  if p_cantidad <= 0 then raise exception 'La cantidad recibida debe ser positiva'; end if;
  if d.cantidad_recibida + p_cantidad > d.cantidad then
    raise exception 'Se pidieron % y ya llegaron %: no se reciben % más', d.cantidad, d.cantidad_recibida, p_cantidad;
  end if;
  insert into inventario.lote_inventario (predio_id, producto_id, bodega_id, origen, origen_tabla, origen_id, fecha_produccion, cantidad_inicial, costo_unitario)
  values (d.predio_id, d.producto_id, p_bodega, 'compra', 'compras.orden_compra_detalle', d.id, coalesce(p_fecha_produccion, current_date), p_cantidad, d.precio_unitario)
  returning id into v_lote;
  perform set_config('guayacan.recibiendo_compra', 'si', true);
  update compras.orden_compra_detalle set cantidad_recibida = cantidad_recibida + p_cantidad where id = p_linea;
  perform compras.estado_recepcion(o.id);
  return v_lote;
end $$;

create or replace function compras.rechazar_linea(p_linea bigint, p_observacion text) returns void language plpgsql as $$
declare d compras.orden_compra_detalle; o compras.orden_compra;
begin
  select * into d from compras.orden_compra_detalle where id = p_linea for update;
  if not found then raise exception 'La línea % no existe', p_linea; end if;
  select * into o from compras.orden_compra where id = d.orden_compra_id for update;
  if o.estado not in ('aprobada', 'parcial') then raise exception 'La orden % está %: se recibe aprobada o parcial', o.numero, o.estado; end if;
  if coalesce(btrim(p_observacion), '') = '' then raise exception 'Rechazar una línea exige la observación de lo que llegó mal'; end if;
  perform set_config('guayacan.recibiendo_compra', 'si', true);
  update compras.orden_compra_detalle set rechazada = true, observacion_recepcion = p_observacion where id = p_linea;
  perform compras.estado_recepcion(o.id);
end $$;

commit;
