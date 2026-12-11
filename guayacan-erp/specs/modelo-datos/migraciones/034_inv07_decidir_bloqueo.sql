-- GuayacanERP · Migración 034 · INV-07: decidir sobre un lote bloqueado
-- inventario.decidir_bloqueo (administrador, encargado de finca): liberar o descartar un lote bloqueado, y bloquear uno
-- a mano por calidad o sanidad. Con el retiro del mercado abierto (VTA-12) se descarta pero no se libera
-- (decisión del usuario, 11 dic 2026). Toda decisión lleva una observación de lo revisado.
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/034_inv07_decidir_bloqueo.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo)
select 'inventario.decidir_bloqueo', 'Bloquear lotes y decidir si se liberan o se descartan', 'inventario'
where not exists (select 1 from nucleo.permiso where codigo = 'inventario.decidir_bloqueo');

insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'inventario.decidir_bloqueo'
where r.codigo in ('administrador', 'encargado_finca')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);

create or replace function inventario.aplicar_bloqueo() returns trigger language plpgsql as $$
declare v_lote record;
begin
  select * into v_lote from inventario.lote_inventario where id = new.lote_inventario_id for update;
  if tg_op = 'INSERT' then
    if new.decision <> 'pendiente' then raise exception 'Un bloqueo nace pendiente'; end if;
    update inventario.lote_inventario set estado = 'bloqueado' where id = new.lote_inventario_id and estado in ('disponible', 'agotado');
    insert into nucleo.evento_salida (predio_id, tipo_evento, entidad, entidad_id, carga)
    values (new.predio_id, 'lote.bloqueado', 'inventario.lote_inventario', new.lote_inventario_id, jsonb_build_object('motivo', new.motivo, 'codigo_lote', v_lote.codigo_lote));
    perform comercial.registrar_huella(new.predio_id, new.lote_inventario_id, 'bloqueado', jsonb_build_object('motivo', new.motivo, 'origen', new.origen_tabla));
    return new;
  end if;
  if old.decision <> 'pendiente' then raise exception 'El bloqueo % ya fue decidido', old.id; end if;
  if new.decision = 'pendiente' then return new; end if;
  if nucleo.agente_actual() is not null then raise exception 'Solo una persona decide sobre un lote bloqueado'; end if;
  if coalesce(btrim(new.observacion), '') = '' then raise exception 'La decisión sobre un lote bloqueado lleva una observación de lo revisado'; end if;
  new.decidido_por := coalesce(new.decidido_por, nucleo.usuario_actual());
  if new.decidido_por is null then raise exception 'La decisión sobre el lote % debe tener responsable', v_lote.codigo_lote; end if;
  new.decidido_en := now();
  if new.decision = 'liberado' then
    -- INV-07: con el retiro del mercado abierto (VTA-12) se puede descartar pero no liberar (decisión del usuario, 11 dic 2026)
    if new.motivo = 'retiro' and exists (select 1 from comercial.retiro_lote where id = new.origen_id and estado <> 'cerrado') then
      raise exception 'El lote % tiene un retiro abierto: no se libera hasta cerrarlo', v_lote.codigo_lote;
    end if;
    if not exists (select 1 from inventario.bloqueo_lote where lote_inventario_id = new.lote_inventario_id and decision = 'pendiente' and id <> new.id) then
      update inventario.lote_inventario set estado = case when fecha_vencimiento < current_date then 'vencido'
                                                         when cantidad_disponible + cantidad_reservada = 0 then 'agotado' else 'disponible' end
      where id = new.lote_inventario_id and estado = 'bloqueado';
    end if;
  else
    if v_lote.cantidad_disponible > 0 then
      insert into inventario.movimiento_inventario (predio_id, lote_inventario_id, tipo, cantidad, causa_merma, costo_unitario, documento_tipo, documento_id, usuario_id)
      values (new.predio_id, new.lote_inventario_id, 'merma', v_lote.cantidad_disponible, 'calidad', v_lote.costo_unitario, 'bloqueo_lote', new.id, new.decidido_por);
    end if;
  end if;
  perform comercial.registrar_huella(new.predio_id, new.lote_inventario_id, new.decision, jsonb_build_object('bloqueo_id', new.id, 'decidido_por', new.decidido_por));
  return new;
end $$;

commit;
