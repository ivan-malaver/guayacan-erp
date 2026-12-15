-- GuayacanERP · Migración 066 · DOC-01 y DOC-02: revisión por otra persona y avisos de vencimiento
-- Columna enviada_por en documental.version_documento; documental.validar_version() exige borrador -> en revisión ->
-- aprobada por una persona distinta de quien la envió; documental.avisar_vencimientos() avisa a 30, 15 y 1 día;
-- permisos documental.gestionar y documental.aprobar (administrador, encargado de finca).
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/066_doc01_doc02_documental.sql
\set ON_ERROR_STOP 1
begin;

alter table documental.version_documento add column if not exists enviada_por bigint;
alter table documental.version_documento drop constraint if exists fk_version_documento_enviada_por;
alter table documental.version_documento add constraint fk_version_documento_enviada_por foreign key (enviada_por) references nucleo.usuario(id);
create index if not exists ix_version_documento_enviada_por on documental.version_documento (enviada_por);
comment on column documental.version_documento.enviada_por is 'Quién la envió a revisión; la aprueba otra persona (DOC-01)';
insert into nucleo.permiso (codigo, nombre, modulo) select 'documental.gestionar', 'Crear documentos, subir versiones y vincularlos', 'documental'
where not exists (select 1 from nucleo.permiso where codigo = 'documental.gestionar');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'documental.gestionar'
where r.codigo in ('administrador', 'encargado_finca')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);
insert into nucleo.permiso (codigo, nombre, modulo) select 'documental.aprobar', 'Enviar a revisión y aprobar versiones de documentos', 'documental'
where not exists (select 1 from nucleo.permiso where codigo = 'documental.aprobar');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'documental.aprobar'
where r.codigo in ('administrador', 'encargado_finca')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);

create or replace function documental.validar_version() returns trigger language plpgsql as $$
begin
  if tg_op = 'UPDATE' and old.estado in ('aprobada', 'obsoleta') and (new.archivo_url <> old.archivo_url or new.hash_sha256 <> old.hash_sha256) then
    raise exception 'Una versión aprobada no cambia su archivo: cree una versión nueva';
  end if;
  if tg_op = 'UPDATE' and old.estado = 'obsoleta' and new.estado <> 'obsoleta' then raise exception 'Una versión obsoleta no vuelve a estar vigente'; end if;
  -- DOC-01 pasos 3 y 4: borrador -> en revisión -> aprobada, y la aprueba otra persona
  if tg_op = 'UPDATE' and new.estado = 'en_revision' and old.estado <> 'en_revision' then
    if old.estado <> 'borrador' then raise exception 'Solo un borrador se envía a revisión'; end if;
    new.enviada_por := nucleo.usuario_actual();
  end if;
  if tg_op = 'UPDATE' and new.estado = 'aprobada' and old.estado <> 'aprobada' then
    if old.estado <> 'en_revision' then raise exception 'Solo se aprueba una versión en revisión'; end if;
    if old.enviada_por = nucleo.usuario_actual() then
      raise exception 'La aprueba una persona distinta de quien la envió a revisión';
    end if;
  end if;
  if new.estado = 'aprobada' and (tg_op = 'INSERT' or old.estado <> 'aprobada') then
    perform nucleo.exigir_persona('aprobar documentos');
    new.aprobada_por := coalesce(new.aprobada_por, nucleo.usuario_actual());
    new.aprobada_en := now(); new.vigente_desde := coalesce(new.vigente_desde, current_date);
  end if;
  return new;
end $$;
-- DOC-02 pasos 2 y 3: cada noche avisa al responsable a 30, 15 y 1 día del vencimiento, una vez por versión y momento.
create or replace function documental.avisar_vencimientos() returns integer language plpgsql as $$
declare n integer;
begin
  insert into nucleo.evento_salida (predio_id, tipo_evento, entidad, entidad_id, carga)
  select d.predio_id, 'documental.documento_por_vencer', 'documental.version_documento', v.id,
         jsonb_build_object('dias', v.vence_en - current_date, 'documento_id', d.id, 'codigo', d.codigo, 'titulo', d.titulo,
                            'responsable_id', d.responsable_id, 'vence', v.vence_en)
  from documental.documento d join documental.version_documento v on v.documento_id = d.id and v.estado = 'aprobada'
  where v.vence_en - current_date in (30, 15, 1)
    and not exists (select 1 from nucleo.evento_salida e where e.tipo_evento = 'documental.documento_por_vencer'
                    and e.entidad_id = v.id and (e.carga->>'dias')::int = v.vence_en - current_date);
  get diagnostics n = row_count;
  return n;
end $$;
comment on function documental.avisar_vencimientos() is 'DOC-02: aviso al responsable a 30, 15 y 1 día del vencimiento de la versión vigente';

commit;
