-- GuayacanERP · Migración 018 · VTA-07: registrar, confirmar y reversar pagos
-- Un pago solo va de pendiente a confirmado y de confirmado a reversado; lo confirmado o reversado no se edita (se
-- reversa y se registra otro), porque el saldo de la factura dejaría de cuadrar con sus pagos. Permiso
-- comercial.confirmar_pago para el contador y el administrador (la API lo exige para confirmar y reversar).
-- Para bases cargadas con esquema_postgresql.sql y datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/018_vta07_pagos.sql
\set ON_ERROR_STOP 1
begin;

create or replace function comercial.aplicar_pago() returns trigger language plpgsql as $$
declare v_delta numeric := 0;
begin
  if new.estado = 'confirmado' and nucleo.agente_actual() is not null then raise exception 'Un agente no puede confirmar pagos'; end if;
  if new.medio = 'pasarela' and new.proveedor_pasarela is null then raise exception 'Indique la pasarela de pago'; end if;
  -- VTA-07: pendiente -> confirmado -> reversado, y lo confirmado o reversado no se edita (el saldo dejaría de cuadrar)
  if tg_op = 'INSERT' and new.estado = 'reversado' then raise exception 'Un pago no nace reversado'; end if;
  if tg_op = 'UPDATE' then
    if new.estado <> old.estado and (old.estado, new.estado) not in (('pendiente', 'confirmado'), ('confirmado', 'reversado')) then
      raise exception 'Un pago % no pasa a %', old.estado, new.estado;
    end if;
    if old.estado <> 'pendiente' and (new.valor, new.factura_id, new.pedido_id, new.medio, new.fecha)
                                     is distinct from (old.valor, old.factura_id, old.pedido_id, old.medio, old.fecha) then
      raise exception 'El pago % ya está %: no se edita; se reversa y se registra otro', old.id, old.estado;
    end if;
  end if;
  if new.factura_id is null then return new; end if;
  if new.estado = 'confirmado' and (tg_op = 'INSERT' or old.estado <> 'confirmado') then v_delta := -new.valor;
  elsif tg_op = 'UPDATE' and old.estado = 'confirmado' and new.estado <> 'confirmado' then v_delta := old.valor; end if;
  if v_delta <> 0 then
    update comercial.factura set saldo = saldo + v_delta where id = new.factura_id;
    if (select saldo from comercial.factura where id = new.factura_id) < 0 then raise exception 'El pago supera el saldo de la factura'; end if;
  end if;
  return new;
end $$;

insert into nucleo.permiso (codigo, nombre, modulo)
select 'comercial.confirmar_pago', 'Confirmar y reversar pagos', 'comercial'
where not exists (select 1 from nucleo.permiso where codigo = 'comercial.confirmar_pago');

insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'comercial.confirmar_pago'
where r.codigo in ('administrador', 'contador')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);

commit;
