-- GuayacanERP · Migración 017 · VTA-05: despachar y entregar un pedido
-- La entrega fallida guarda su motivo (se reprograma con otra entrega) y la base no deja cerrar una entrega sin prueba:
-- entregada con foto o firma y hora de recepción, fallida con el motivo. Permiso comercial.despachar_pedido para el
-- operario de granja, el vendedor y el administrador (la API lo exige con requiere('comercial.despachar_pedido')).
-- Para bases cargadas con esquema_postgresql.sql y datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/017_vta05_despacho_y_entrega.sql
\set ON_ERROR_STOP 1
begin;

alter table comercial.entrega add column if not exists motivo_falla varchar(300);
comment on column comercial.entrega.motivo_falla is 'Por qué no se pudo entregar (entrega fallida; se reprograma)';
alter table comercial.entrega drop constraint if exists ck_entrega_cierre;
alter table comercial.entrega add constraint ck_entrega_cierre check (
  (estado <> 'entregada' or (evidencia_url is not null and fecha_entrega is not null))
  and (estado <> 'fallida' or motivo_falla is not null));

insert into nucleo.permiso (codigo, nombre, modulo)
select 'comercial.despachar_pedido', 'Despachar pedidos y registrar su entrega', 'comercial'
where not exists (select 1 from nucleo.permiso where codigo = 'comercial.despachar_pedido');

insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'comercial.despachar_pedido'
where r.codigo in ('administrador', 'vendedor', 'operario_granja')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);

commit;
