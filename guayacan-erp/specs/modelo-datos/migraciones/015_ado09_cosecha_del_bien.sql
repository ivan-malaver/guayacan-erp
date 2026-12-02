-- GuayacanERP · Migración 015 · ADO-09: registrar la cosecha del bien en su bitácora
-- El operario anota en el seguimiento lo que produjo el bien (fruta, huevos, lana): tipo 'cosecha' con producto y
-- cantidad; el adoptante lo ve en su ficha (ADO-06). Se vende con un pedido normal (VTA-03) y, cuando se vende, la
-- cosecha apunta a ese pedido. ADO-10 liquida el periodo con esas cosechas en el detalle.
-- Para bases cargadas con apendice_a_adopcion.sql anterior. Una base nueva no la necesita: el apéndice ya trae los cambios.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/015_ado09_cosecha_del_bien.sql
\set ON_ERROR_STOP 1
begin;

alter table adopcion.seguimiento add column if not exists producto_id bigint;
alter table adopcion.seguimiento add column if not exists cantidad numeric(12,2);
alter table adopcion.seguimiento add column if not exists pedido_id bigint;
comment on column adopcion.seguimiento.producto_id is 'Producto cosechado (solo cosecha)';
comment on column adopcion.seguimiento.cantidad is 'Cantidad cosechada en la unidad del producto (solo cosecha)';
comment on column adopcion.seguimiento.pedido_id is 'Pedido con que se vendió la cosecha, si ya se vendió';

alter table adopcion.seguimiento drop constraint if exists fk_seguimiento_producto;
alter table adopcion.seguimiento add constraint fk_seguimiento_producto
  foreign key (predio_id, producto_id) references inventario.producto(predio_id, id);
alter table adopcion.seguimiento drop constraint if exists fk_seguimiento_pedido;
alter table adopcion.seguimiento add constraint fk_seguimiento_pedido
  foreign key (predio_id, pedido_id) references comercial.pedido(predio_id, id);

alter table adopcion.seguimiento drop constraint if exists ck_seguimiento_tipo;
alter table adopcion.seguimiento add constraint ck_seguimiento_tipo check (tipo in
  ('siembra', 'video_siembra', 'foto', 'visita', 'sanidad', 'medicion', 'muerte', 'reposicion', 'aviso_mora', 'cosecha'));
-- La cosecha lleva producto y cantidad; los demás registros no llevan ni producto, ni cantidad, ni pedido
alter table adopcion.seguimiento drop constraint if exists ck_seguimiento_cosecha;
alter table adopcion.seguimiento add constraint ck_seguimiento_cosecha check (
  (tipo = 'cosecha' and producto_id is not null and cantidad > 0)
  or (tipo <> 'cosecha' and producto_id is null and cantidad is null and pedido_id is null));

commit;
