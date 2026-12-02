-- GuayacanERP · Migración 019 · VTA-06: facturar un pedido
-- comercial.facturar_pedido() toma el consecutivo de la resolución vigente de la finca (parámetros factura_resolucion,
-- factura_prefijo, factura_desde y factura_hasta, con la misma vigencia); comercial.proteger_factura() no deja editar una
-- factura emitida y solo la deja pasar de pendiente a aceptada (con CUFE) o rechazada (con motivo, y saldo en cero).
-- Columna motivo_rechazo y permiso comercial.facturar (administrador, contador y vendedor).
-- Para bases cargadas con esquema_postgresql.sql y datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/019_vta06_facturar.sql
\set ON_ERROR_STOP 1
begin;

alter table comercial.factura add column if not exists motivo_rechazo varchar(300);
comment on column comercial.factura.motivo_rechazo is 'Por qué la rechazó la DIAN (el pedido se vuelve a facturar con otro número)';

-- VTA-06: la factura de un pedido sale por regla fija con el consecutivo de la resolución vigente de la finca, guardada
-- en parámetros con la misma vigencia: factura_resolucion (número DIAN), factura_prefijo, factura_desde y factura_hasta
create or replace function comercial.facturar_pedido(p_pedido bigint) returns bigint language plpgsql as $$
declare p comercial.pedido; v_desde_vigencia date; v_prefijo text; v_desde integer; v_hasta integer; v_numero integer; v_id bigint;
begin
  if nucleo.agente_actual() is not null then raise exception 'Un agente de IA no factura: la factura sale por regla fija'; end if;
  select * into p from comercial.pedido where id = p_pedido for update;
  if not found then raise exception 'No hay pedido %', p_pedido; end if;
  if not (p.estado in ('despachado', 'entregado') or (p.forma_pago = 'contado' and p.estado in ('confirmado', 'en_preparacion'))) then
    raise exception 'El pedido % está %: se factura despachado, o confirmado si es de contado', p.numero, p.estado;
  end if;
  if exists (select 1 from comercial.factura where pedido_id = p_pedido and estado_dian <> 'rechazada') then
    raise exception 'El pedido % ya está facturado', p.numero;
  end if;
  select vigente_desde into v_desde_vigencia from nucleo.parametro
  where clave = 'factura_resolucion' and predio_id = nucleo.predio_actual()
    and vigente_desde <= current_date and (vigente_hasta is null or vigente_hasta >= current_date)
  order by vigente_desde desc limit 1;
  if not found then raise exception 'La finca no tiene una resolución de facturación vigente (parámetros factura_*)'; end if;
  select max(valor) filter (where clave = 'factura_prefijo'), max(valor) filter (where clave = 'factura_desde')::integer,
         max(valor) filter (where clave = 'factura_hasta')::integer
    into v_prefijo, v_desde, v_hasta
  from nucleo.parametro where predio_id = nucleo.predio_actual() and vigente_desde = v_desde_vigencia;
  -- Un consecutivo a la vez por prefijo en la finca
  perform pg_advisory_xact_lock(hashtext('factura:' || v_prefijo), nucleo.predio_actual()::integer);
  v_numero := greatest(coalesce((select max(numero) from comercial.factura where prefijo = v_prefijo), 0) + 1, v_desde);
  if v_numero > v_hasta then
    raise exception 'Se agotó el rango autorizado de la resolución (% de % a %)', v_prefijo, v_desde, v_hasta;
  end if;
  insert into comercial.factura (prefijo, numero, pedido_id, cliente_id, fecha_emision, subtotal, iva, total, forma_pago)
  values (v_prefijo, v_numero, p.id, p.cliente_id, now(), p.total - p.impuestos, p.impuestos, p.total, p.forma_pago)
  returning id into v_id;
  return v_id;
end $$;
comment on function comercial.facturar_pedido(bigint) is 'VTA-06: factura un pedido despachado (o confirmado de contado) con los precios congelados y el consecutivo de la resolución vigente';

-- VTA-06: una factura emitida no se edita (un error se corrige con nota crédito) y ante la DIAN solo pasa de pendiente
-- a aceptada (con CUFE) o rechazada (con motivo). Los pagos confirmados sí mueven el saldo
create or replace function comercial.proteger_factura() returns trigger language plpgsql as $$
begin
  if (new.prefijo, new.numero, new.pedido_id, new.cliente_id, new.fecha_emision, new.subtotal, new.iva, new.total, new.forma_pago,
      new.fecha_vencimiento) is distinct from (old.prefijo, old.numero, old.pedido_id, old.cliente_id, old.fecha_emision, old.subtotal,
      old.iva, old.total, old.forma_pago, old.fecha_vencimiento) then
    raise exception 'La factura %-% ya se emitió: no se edita (un error se corrige con nota crédito)', old.prefijo, old.numero;
  end if;
  if new.estado_dian <> old.estado_dian then
    if old.estado_dian <> 'pendiente' or new.estado_dian not in ('aceptada', 'rechazada') then
      raise exception 'Una factura % ante la DIAN no pasa a %', old.estado_dian, new.estado_dian;
    end if;
    if new.estado_dian = 'aceptada' and new.cufe is null then raise exception 'Una factura aceptada por la DIAN lleva su CUFE'; end if;
    if new.estado_dian = 'rechazada' then
      if new.motivo_rechazo is null then raise exception 'Una factura rechazada por la DIAN lleva el motivo'; end if;
      new.saldo := 0;  -- no se cobra: el pedido se factura otra vez y esa factura es la que queda en cartera
    end if;
  elsif old.estado_dian <> 'pendiente' and (new.cufe, new.xml_url, new.pdf_url, new.motivo_rechazo)
                                           is distinct from (old.cufe, old.xml_url, old.pdf_url, old.motivo_rechazo) then
    raise exception 'La factura %-% ya está % ante la DIAN: no se edita', old.prefijo, old.numero, old.estado_dian;
  end if;
  return new;
end $$;
drop trigger if exists tg_factura_proteger on comercial.factura;
create trigger tg_factura_proteger before update on comercial.factura for each row execute function comercial.proteger_factura();

insert into nucleo.permiso (codigo, nombre, modulo)
select 'comercial.facturar', 'Facturar pedidos', 'comercial'
where not exists (select 1 from nucleo.permiso where codigo = 'comercial.facturar');

insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'comercial.facturar'
where r.codigo in ('administrador', 'contador', 'vendedor')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);

commit;
