-- GuayacanERP · Migración 035 · INV-03: escanear un código y pesar con báscula
-- La base resuelve cada escaneo (etiqueta y resultado) y no deja vender con un peso no estable.
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/035_inv03_escanear_pesar.sql
\set ON_ERROR_STOP 1
begin;

-- 2.3c INV-03: la base resuelve cada escaneo (también los que llegan sin conexión): busca la etiqueta por el código
-- leído y decide el resultado; lo que mande el cliente no cuenta. Para sacar o despachar, el lote debe poder venderse.
create or replace function inventario.resolver_lectura() returns trigger language plpgsql as $$
declare v_etiqueta inventario.etiqueta; v_lote inventario.lote_inventario;
begin
  select * into v_etiqueta from inventario.etiqueta where predio_id = new.predio_id and codigo = btrim(new.codigo_leido);
  new.etiqueta_id := v_etiqueta.id;
  if v_etiqueta.id is null then new.resultado := 'desconocido'; return new; end if;
  if v_etiqueta.anulada then new.resultado := 'anulado'; return new; end if;
  select * into v_lote from inventario.lote_inventario where id = v_etiqueta.lote_inventario_id;
  new.resultado := case when v_lote.estado = 'vencido' or v_lote.fecha_vencimiento < current_date then 'vencido'
                        when new.accion in ('salida', 'despacho') and not inventario.puede_venderse(v_lote) then 'rechazado'
                        else 'ok' end;
  return new;
end $$;
drop trigger if exists tg_lectura_resolver on inventario.lectura_codigo;
create trigger tg_lectura_resolver before insert on inventario.lectura_codigo for each row execute function inventario.resolver_lectura();
-- Una lectura o un pesaje es lo que pasó: no se edita ni se borra (se escanea o se pesa otra vez)
drop trigger if exists tg_lectura_inmutable on inventario.lectura_codigo;
create trigger tg_lectura_inmutable before update or delete on inventario.lectura_codigo for each row execute function nucleo.impedir_cambio();
drop trigger if exists tg_pesaje_inmutable on inventario.pesaje;
create trigger tg_pesaje_inmutable before update or delete on inventario.pesaje for each row execute function nucleo.impedir_cambio();

-- INV-03 3b: un peso no estable no respalda una venta (el digitado sí, y queda marcado por su origen)
create or replace function inventario.exigir_peso_estable() returns trigger language plpgsql as $$
begin
  if new.pesaje_id is not null and new.tipo in ('reserva', 'salida_venta')
     and not (select estable from inventario.pesaje where id = new.pesaje_id) then
    raise exception 'Un peso no estable no se acepta para vender: espere a que la báscula se estabilice';
  end if;
  return new;
end $$;
drop trigger if exists tg_movimiento_peso_estable on inventario.movimiento_inventario;
create trigger tg_movimiento_peso_estable before insert on inventario.movimiento_inventario for each row execute function inventario.exigir_peso_estable();

commit;
