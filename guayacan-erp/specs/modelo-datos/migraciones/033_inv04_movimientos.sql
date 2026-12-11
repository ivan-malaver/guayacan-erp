-- GuayacanERP · Migración 033 · INV-04: registrar merma, ajuste o traslado
-- inventario.registrar_movimiento (administrador, encargado de finca, operario de granja): merma, consumo interno y
-- traslado. inventario.ajustar_inventario (administrador, encargado de finca): ajustes de entrada y salida.
-- Decisiones del usuario (11 dic 2026): el traslado mueve el lote completo; la observación es obligatoria en una
-- merma por causa «otro».
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/033_inv04_movimientos.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo)
select v.codigo, v.nombre, 'inventario' from (values
  ('inventario.registrar_movimiento', 'Registrar mermas, consumos y traslados de lotes'),
  ('inventario.ajustar_inventario', 'Ajustar el inventario de un lote (entrada o salida)')) v(codigo, nombre)
where not exists (select 1 from nucleo.permiso p where p.codigo = v.codigo);

insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on (r.codigo, p.codigo) in (
  ('administrador', 'inventario.registrar_movimiento'), ('encargado_finca', 'inventario.registrar_movimiento'),
  ('operario_granja', 'inventario.registrar_movimiento'),
  ('administrador', 'inventario.ajustar_inventario'), ('encargado_finca', 'inventario.ajustar_inventario'))
where not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);

alter table inventario.movimiento_inventario add column if not exists observacion text;
comment on column inventario.movimiento_inventario.observacion is 'Qué pasó, en palabras de quien lo registra; obligatoria en una merma por causa otro';

create or replace function inventario.aplicar_movimiento() returns trigger language plpgsql as $$
declare v_lote record; v_disp numeric; v_res numeric;
begin
  if new.cantidad <= 0 then raise exception 'La cantidad del movimiento debe ser positiva'; end if;
  if new.tipo = 'merma' and new.causa_merma is null then raise exception 'Toda merma debe indicar su causa'; end if;
  if new.tipo = 'merma' and new.causa_merma = 'otro' and coalesce(btrim(new.observacion), '') = '' then
    raise exception 'Una merma por otra causa debe explicar qué pasó en la observación';
  end if;
  select * into v_lote from inventario.lote_inventario where id = new.lote_inventario_id for update;
  v_disp := v_lote.cantidad_disponible; v_res := v_lote.cantidad_reservada;
  case new.tipo
    when 'entrada', 'ajuste_entrada', 'traslado_entrada' then v_disp := v_disp + new.cantidad;
    when 'reserva' then v_disp := v_disp - new.cantidad; v_res := v_res + new.cantidad;
    when 'liberacion' then v_res := v_res - new.cantidad; v_disp := v_disp + new.cantidad;
    when 'salida_venta' then v_res := v_res - new.cantidad;
    else v_disp := v_disp - new.cantidad;  -- consumo_interno, merma, ajuste_salida, traslado_salida
  end case;
  if v_disp < 0 or v_res < 0 then
    raise exception 'Inventario insuficiente en el lote %: disponible %, reservado %, se pidió % (%)',
      v_lote.codigo_lote, v_lote.cantidad_disponible, v_lote.cantidad_reservada, new.cantidad, new.tipo;
  end if;
  if new.tipo in ('reserva', 'salida_venta') and v_lote.estado in ('vencido', 'bloqueado') then
    raise exception 'El lote % está % y no se puede vender', v_lote.codigo_lote, v_lote.estado;
  end if;
  perform set_config('guayacan.desde_kardex', 'si', true);
  update inventario.lote_inventario set cantidad_disponible = v_disp, cantidad_reservada = v_res,
    estado = case when v_disp + v_res = 0 and estado = 'disponible' then 'agotado'
                  when v_disp + v_res > 0 and estado = 'agotado' then 'disponible' else estado end
  where id = new.lote_inventario_id;
  perform set_config('guayacan.desde_kardex', 'no', true);
  return null;
end $$;
-- INV-04 traslado: el lote completo cambia de bodega (decisión del usuario, 11 dic 2026). Lo disponible sale y entra
-- en el kardex (el saldo no cambia; lo reservado viaja con el lote); documento_id es la bodega destino. Si la
-- condición cambia (nevera <-> ambiente), tg_lote_vencimiento recalcula el vencimiento estimado.
create or replace function inventario.trasladar_lote(p_lote bigint, p_bodega bigint) returns void language plpgsql as $$
declare v_lote inventario.lote_inventario; v_refrigerada boolean;
begin
  select * into v_lote from inventario.lote_inventario where id = p_lote for update;
  if not found then raise exception 'El lote % no existe', p_lote; end if;
  select refrigerada into v_refrigerada from inventario.bodega where id = p_bodega;
  if not found then raise exception 'La bodega % no existe', p_bodega; end if;
  if v_lote.bodega_id = p_bodega then raise exception 'El lote % ya está en esa bodega', v_lote.codigo_lote; end if;
  if v_lote.cantidad_disponible + v_lote.cantidad_reservada = 0 then
    raise exception 'El lote % no tiene existencias para trasladar', v_lote.codigo_lote;
  end if;
  if v_lote.cantidad_disponible > 0 then
    insert into inventario.movimiento_inventario (predio_id, lote_inventario_id, tipo, cantidad, costo_unitario, documento_tipo, documento_id, usuario_id)
    values (v_lote.predio_id, p_lote, 'traslado_salida', v_lote.cantidad_disponible, v_lote.costo_unitario, 'traslado_bodega', p_bodega, nucleo.usuario_actual());
  end if;
  update inventario.lote_inventario set bodega_id = p_bodega, condicion_almacenamiento = case when v_refrigerada then 'refrigerado' else 'ambiente' end
  where id = p_lote;
  if v_lote.cantidad_disponible > 0 then
    insert into inventario.movimiento_inventario (predio_id, lote_inventario_id, tipo, cantidad, costo_unitario, documento_tipo, documento_id, usuario_id)
    values (v_lote.predio_id, p_lote, 'traslado_entrada', v_lote.cantidad_disponible, v_lote.costo_unitario, 'traslado_bodega', p_bodega, nucleo.usuario_actual());
  end if;
end $$;

commit;
