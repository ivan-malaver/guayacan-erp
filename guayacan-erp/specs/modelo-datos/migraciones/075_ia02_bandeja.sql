-- GuayacanERP · Migración 075 · IA-02: resolver la bandeja de aprobaciones
-- ia.proteger_solicitud() exige una persona y motivo al rechazar y no deja volver atrás lo resuelto;
-- ia.resolver_solicitud() aprueba o rechaza solo lo pendiente y sin vencer; ia.vencer_solicitudes() marca las
-- vencidas y avisa al agente; permiso ia.resolver_bandeja (administrador).
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/075_ia02_bandeja.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo) select 'ia.resolver_bandeja', 'Aprobar o rechazar lo que proponen los agentes', 'ia'
where not exists (select 1 from nucleo.permiso where codigo = 'ia.resolver_bandeja');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'ia.resolver_bandeja'
where r.codigo in ('administrador')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);

-- IA-02: la bandeja la resuelve una persona (3a). Pendiente -> aprobada, rechazada (con motivo) o ejecutada (cuando el
-- caso de uso ejecuta al aprobar, p. ej. VTA-02); pendiente -> vencida la marca el sistema (3b); aprobada -> ejecutada o
-- fallida la reporta el servicio de agentes. Lo resuelto no vuelve atrás.
create or replace function ia.proteger_solicitud() returns trigger language plpgsql as $$
begin
  if new.estado = old.estado then return new; end if;
  if old.estado = 'pendiente' and new.estado in ('aprobada', 'rechazada', 'ejecutada') then
    perform nucleo.exigir_persona('resolver la bandeja de aprobaciones');
    if new.estado = 'rechazada' and nullif(btrim(new.motivo), '') is null then
      raise exception 'Para rechazar la solicitud % escriba el motivo', old.id;
    end if;
    new.resuelto_por := coalesce(new.resuelto_por, nucleo.usuario_actual()); new.resuelto_en := now();
  elsif not (old.estado = 'pendiente' and new.estado = 'vencida' or old.estado = 'aprobada' and new.estado in ('ejecutada', 'fallida')) then
    raise exception 'La solicitud % ya está %', old.id, old.estado;
  end if;
  return new;
end $$;
drop trigger if exists tg_solicitud_aprobacion_proteger on ia.solicitud_aprobacion;
create trigger tg_solicitud_aprobacion_proteger before update on ia.solicitud_aprobacion for each row execute function ia.proteger_solicitud();

-- IA-02 3b: las pendientes que vencieron quedan vencidas y el agente se entera por el evento.
create or replace function ia.vencer_solicitudes() returns integer language plpgsql as $$
declare n integer;
begin
  with vencidas as (update ia.solicitud_aprobacion set estado = 'vencida' where estado = 'pendiente' and vence_en < now()
                    returning id, predio_id, agente_id, entidad, entidad_id)
  insert into nucleo.evento_salida (predio_id, tipo_evento, entidad, entidad_id, carga)
  select predio_id, 'ia.solicitud_vencida', 'ia.solicitud_aprobacion', id,
         jsonb_build_object('agente_id', agente_id, 'entidad', entidad, 'entidad_id', entidad_id) from vencidas;
  get diagnostics n = row_count;
  return n;
end $$;

-- IA-02 pasos 3 y 4: aprobar (con la carga editada, si llega) o rechazar una solicitud pendiente y sin vencer.
create or replace function ia.resolver_solicitud(p_id bigint, p_aprobar boolean, p_motivo text, p_carga jsonb default null)
returns ia.solicitud_aprobacion language plpgsql as $$
declare v ia.solicitud_aprobacion;
begin
  select * into v from ia.solicitud_aprobacion where id = p_id for update;
  if not found then raise exception 'No hay solicitud de aprobación %', p_id; end if;
  if v.estado <> 'pendiente' then raise exception 'La solicitud % ya está %', p_id, v.estado; end if;
  if v.vence_en < now() then raise exception 'La solicitud % venció el %', p_id, to_char(v.vence_en, 'YYYY-MM-DD HH24:MI'); end if;
  update ia.solicitud_aprobacion set estado = case when p_aprobar then 'aprobada' else 'rechazada' end, motivo = p_motivo,
         carga = coalesce(p_carga, carga)
   where id = p_id returning * into v;
  return v;
end $$;

commit;
