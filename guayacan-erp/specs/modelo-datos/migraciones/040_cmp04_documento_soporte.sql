-- GuayacanERP · Migración 040 · CMP-04: emitir un documento soporte electrónico
-- compras.emitir_documento_soporte (administrador, contador). Lo genera una persona con regla fija (no la IA) y el
-- consecutivo DS-n; aceptado no cambia; rechazado se corrige y se reenvía (2a). Columnas xml_url y motivo_rechazo.
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/040_cmp04_documento_soporte.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo) select 'compras.emitir_documento_soporte', 'Generar y transmitir documentos soporte', 'compras'
where not exists (select 1 from nucleo.permiso where codigo = 'compras.emitir_documento_soporte');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'compras.emitir_documento_soporte'
where r.codigo in ('administrador', 'contador')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);
alter table compras.documento_soporte add column if not exists xml_url varchar(300);
alter table compras.documento_soporte add column if not exists motivo_rechazo text;
comment on column compras.documento_soporte.xml_url is 'XML firmado del documento aceptado';
comment on column compras.documento_soporte.motivo_rechazo is 'Por qué lo rechazó la DIAN, para corregir y reenviar';


-- CMP-04: el documento soporte lo genera una persona con regla fija (no la IA), con el consecutivo DS-n de la finca;
-- aceptado por la DIAN ya no cambia; rechazado se corrige y se reenvía (2a)
create or replace function compras.preparar_documento_soporte() returns trigger language plpgsql as $$
begin
  if tg_op = 'INSERT' then
    if nucleo.agente_actual() is not null then raise exception 'Un agente de IA no genera documentos soporte: los genera una regla fija'; end if;
    if new.estado_dian <> 'pendiente' then raise exception 'Un documento soporte nace pendiente'; end if;
    new.fecha := coalesce(new.fecha, current_date);
    new.prefijo := coalesce(nullif(new.prefijo, ''), 'DS');
    if new.numero is null then
      perform pg_advisory_xact_lock(hashtext('documento_soporte:' || new.prefijo), new.predio_id::integer);
      new.numero := coalesce((select max(numero) from compras.documento_soporte where predio_id = new.predio_id and prefijo = new.prefijo), 0) + 1;
    end if;
  elsif old.estado_dian = 'aceptado' then
    raise exception 'El documento soporte %-% ya fue aceptado por la DIAN y no cambia', old.prefijo, old.numero;
  elsif (new.prefijo, new.numero, new.proveedor_id) is distinct from (old.prefijo, old.numero, old.proveedor_id) then
    raise exception 'El número y el proveedor de un documento soporte no cambian';
  end if;
  if new.total <= 0 then raise exception 'El total del documento soporte debe ser positivo'; end if;
  if new.orden_compra_id is not null and new.proveedor_id <> (select proveedor_id from compras.orden_compra where id = new.orden_compra_id) then
    raise exception 'El documento soporte es del mismo proveedor de la orden de compra';
  end if;
  return new;
end $$;
drop trigger if exists tg_documento_soporte_preparar on compras.documento_soporte;
create trigger tg_documento_soporte_preparar before insert or update on compras.documento_soporte for each row execute function compras.preparar_documento_soporte();

commit;
