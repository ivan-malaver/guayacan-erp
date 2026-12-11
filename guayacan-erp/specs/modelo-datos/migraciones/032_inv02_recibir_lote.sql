-- GuayacanERP · Migración 032 · INV-02: recibir un lote en bodega y etiquetarlo
-- Permiso inventario.recibir_lote (administrador, encargado de finca, operario de granja): crear lotes y marcar sus
-- etiquetas impresas. Decisiones del usuario (11 dic 2026): el lote toma la condición de su bodega (2a), la base
-- arma el código si no viene (SKU-AAAAMMDD-n) y la etiqueta nace con el lote, pendiente de imprimir (4a).
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/032_inv02_recibir_lote.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo)
select 'inventario.recibir_lote', 'Recibir lotes en bodega y etiquetarlos', 'inventario'
where not exists (select 1 from nucleo.permiso where codigo = 'inventario.recibir_lote');

insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'inventario.recibir_lote'
where r.codigo in ('administrador', 'encargado_finca', 'operario_granja')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);

-- INV-02: el lote toma la condición de su bodega (2a) y, si no trae código, la base lo arma (SKU-AAAAMMDD-n).
-- Corre antes de tg_lote_vencimiento (orden alfabético) para que el vencimiento use la vida útil correcta.
create or replace function inventario.preparar_lote() returns trigger language plpgsql as $$
begin
  new.condicion_almacenamiento := case when (select refrigerada from inventario.bodega where id = new.bodega_id) then 'refrigerado' else 'ambiente' end;
  if coalesce(new.codigo_lote, '') = '' then
    -- shortcut: dos recepciones simultáneas del mismo producto y día pueden tomar el mismo n (la segunda da 409); usar una secuencia si pasa
    select left(p.sku, 17) || '-' || to_char(new.fecha_produccion, 'YYYYMMDD') || '-' || (count(l.id) + 1) into new.codigo_lote
    from inventario.producto p left join inventario.lote_inventario l on l.producto_id = p.id and l.fecha_produccion = new.fecha_produccion
    where p.id = new.producto_id group by p.sku;
  end if;
  return new;
end $$;
drop trigger if exists tg_lote_preparar on inventario.lote_inventario;
create trigger tg_lote_preparar before insert on inventario.lote_inventario for each row execute function inventario.preparar_lote();

-- INV-02 4a: la etiqueta QR nace con el lote, pendiente de imprimir (impresa_en vacío). Su código es el del lote, así
-- que un código de lote no se repite en la finca aunque sea de otro producto (el escáner debe dar con un solo lote).
create or replace function inventario.etiquetar_lote() returns trigger language plpgsql as $$
begin
  insert into inventario.etiqueta (predio_id, lote_inventario_id, codigo, simbologia) values (new.predio_id, new.id, new.codigo_lote, 'qr');
  return null;
end $$;
drop trigger if exists tg_lote_etiqueta on inventario.lote_inventario;
create trigger tg_lote_etiqueta after insert on inventario.lote_inventario for each row execute function inventario.etiquetar_lote();

commit;
