-- GuayacanERP · Migración 020 · VTA-08: vender a crédito y controlar la cartera
-- comercial.confirmar_pedido(): el cupo cuenta también los pedidos a crédito confirmados que aún no se facturan, y el
-- cliente queda bloqueado (for update) mientras se compara. comercial.proteger_credito(): cupo y plazo solo los cambia
-- una persona con comercial.asignar_credito. comercial.recordar_vencimientos(): recordatorios antes y al vencer.
-- Permisos comercial.ver_cartera y comercial.asignar_credito; parámetro dias_recordatorio_cartera (3).
-- Para bases cargadas con esquema_postgresql.sql y datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/020_vta08_credito_y_cartera.sql
\set ON_ERROR_STOP 1
begin;

create or replace function comercial.confirmar_pedido(p_pedido bigint) returns void language plpgsql as $$
declare d record; v_ped record; v_cli record; v_total numeric; v_cartera numeric;
begin
  select * into v_ped from comercial.pedido where id = p_pedido for update;
  if v_ped.estado <> 'borrador' then raise exception 'El pedido % está % y no se puede confirmar', v_ped.numero, v_ped.estado; end if;
  if v_ped.forma_pago = 'credito' then
    perform nucleo.exigir_funcion('venta_credito');
    -- for update: dos pedidos a crédito del mismo cliente se confirman uno tras otro, sin pasar juntos el cupo
    select * into v_cli from terceros.cliente where id = v_ped.cliente_id for update;
    if v_cli.bloqueado_por_mora then raise exception 'El cliente tiene facturas vencidas: no puede comprar a crédito'; end if;
  end if;
  for d in select pd.id, pp.vigente_hasta from comercial.pedido_detalle pd join comercial.precio_producto pp on pp.id = pd.precio_producto_id
           where pd.pedido_id = p_pedido loop
    if d.vigente_hasta is not null then
      raise exception 'El precio de la línea % cambió después de crear el pedido; actualícelo antes de confirmar', d.id;
    end if;
    perform inventario.reservar_fefo(d.id);
  end loop;
  update comercial.pedido p set estado = 'confirmado',
    subtotal = t.sub, descuento = t.des, impuestos = t.iva, total = t.sub - t.des + t.iva + p.valor_domicilio
  from (select coalesce(sum(cantidad * precio_unitario), 0) sub, coalesce(sum(descuento), 0) des,
               coalesce(sum(round((cantidad * precio_unitario - descuento) * tarifa_iva / 100, 2)), 0) iva
        from comercial.pedido_detalle where pedido_id = p_pedido) t
  where p.id = p_pedido
  returning p.total into v_total;
  if v_ped.forma_pago = 'credito' then
    -- Cartera abierta: saldo de sus facturas más los pedidos a crédito ya confirmados que aún no se facturan (VTA-08)
    select coalesce(sum(saldo), 0) + coalesce((select sum(p.total) from comercial.pedido p
             where p.cliente_id = v_ped.cliente_id and p.id <> p_pedido and p.forma_pago = 'credito'
               and p.estado in ('confirmado', 'en_preparacion', 'despachado', 'entregado')
               and not exists (select 1 from comercial.factura f where f.pedido_id = p.id and f.estado_dian <> 'rechazada')), 0)
      into v_cartera from comercial.factura where cliente_id = v_ped.cliente_id and saldo > 0;
    if v_cartera + v_total > v_cli.cupo_credito then
      raise exception 'Cupo de crédito insuficiente: cartera %, pedido %, cupo %', v_cartera, v_total, v_cli.cupo_credito;
    end if;
  end if;
  insert into nucleo.evento_salida (predio_id, tipo_evento, entidad, entidad_id, carga)
  values (v_ped.predio_id, 'pedido.confirmado', 'comercial.pedido', p_pedido, jsonb_build_object('numero', v_ped.numero, 'cliente_id', v_ped.cliente_id));
end $$;

-- VTA-08: cupo y plazo de crédito los asigna una persona con permiso (no el vendedor que vende, ni un agente)
create or replace function comercial.proteger_credito() returns trigger language plpgsql as $$
begin
  if (tg_op = 'INSERT' and (new.cupo_credito <> 0 or new.dias_plazo <> 0))
     or (tg_op = 'UPDATE' and (new.cupo_credito, new.dias_plazo) is distinct from (old.cupo_credito, old.dias_plazo)) then
    perform nucleo.exigir_persona('asignar cupo y plazo de crédito');
    if nucleo.usuario_actual() is not null and not nucleo.tiene_permiso(nucleo.usuario_actual(), 'comercial.asignar_credito') then
      raise exception 'Asignar cupo y plazo de crédito exige el permiso comercial.asignar_credito' using errcode = '42501';
    end if;
  end if;
  return new;
end $$;
drop trigger if exists tg_cliente_credito on terceros.cliente;
create trigger tg_cliente_credito before insert or update on terceros.cliente for each row execute function comercial.proteger_credito();

-- VTA-08 paso 4 · Tarea diaria: un recordatorio por factura a crédito cuando faltan dias_recordatorio_cartera días o
-- menos para el vencimiento, y otro cuando ya venció (evento comercial.recordatorio_cartera; correo o SMS lo escuchan)
create or replace function comercial.recordar_vencimientos() returns integer language plpgsql as $$
declare v_dias integer := coalesce(nucleo.parametro_valor('dias_recordatorio_cartera'), 3)::integer; n integer;
begin
  insert into nucleo.evento_salida (predio_id, tipo_evento, entidad, entidad_id, carga)
  select f.predio_id, 'comercial.recordatorio_cartera', 'comercial.factura', f.id,
         jsonb_build_object('momento', m.momento, 'cliente_id', f.cliente_id, 'factura', f.prefijo || '-' || f.numero,
                            'saldo', f.saldo, 'vence', f.fecha_vencimiento)
  from comercial.factura f
  cross join lateral (select case when f.fecha_vencimiento < current_date then 'vencida'
                                  when f.fecha_vencimiento <= current_date + v_dias then 'antes' end as momento) m
  where f.saldo > 0 and f.forma_pago = 'credito' and f.estado_dian <> 'rechazada' and m.momento is not null
    and not exists (select 1 from nucleo.evento_salida e where e.tipo_evento = 'comercial.recordatorio_cartera'
                    and e.entidad_id = f.id and e.carga->>'momento' = m.momento);
  get diagnostics n = row_count;
  return n;
end $$;
comment on function comercial.recordar_vencimientos() is 'VTA-08: recordatorio antes del vencimiento y otro al vencer, una sola vez cada uno por factura a crédito';

insert into nucleo.permiso (codigo, nombre, modulo)
select 'comercial.ver_cartera', 'Ver la cartera por edades', 'comercial'
where not exists (select 1 from nucleo.permiso where codigo = 'comercial.ver_cartera');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'comercial.ver_cartera'
where r.codigo in ('administrador', 'contador', 'vendedor')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);

insert into nucleo.permiso (codigo, nombre, modulo)
select 'comercial.asignar_credito', 'Asignar cupo y plazo de crédito a clientes', 'comercial'
where not exists (select 1 from nucleo.permiso where codigo = 'comercial.asignar_credito');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'comercial.asignar_credito'
where r.codigo in ('administrador', 'contador')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);

insert into nucleo.parametro (clave, valor, tipo_dato, vigente_desde, descripcion)
select 'dias_recordatorio_cartera', '3', 'entero', '2026-01-01', 'Días antes del vencimiento en que se recuerda una factura a crédito'
where not exists (select 1 from nucleo.parametro where clave = 'dias_recordatorio_cartera' and predio_id is null);

commit;
