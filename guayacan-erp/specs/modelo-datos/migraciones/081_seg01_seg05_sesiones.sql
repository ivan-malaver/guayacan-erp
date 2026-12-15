-- GuayacanERP · Migración 081 · SEG-01 y SEG-05: sesiones revocables y bloqueos
-- Columna motivo_levantamiento en seguridad.bloqueo; seguridad.proteger_sesion() y seguridad.proteger_bloqueo() (una
-- vez, con motivo, por una persona); seguridad.revocar_al_desactivar() cierra las sesiones del usuario desactivado.
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/081_seg01_seg05_sesiones.sql
\set ON_ERROR_STOP 1
begin;

alter table seguridad.bloqueo add column if not exists motivo_levantamiento varchar(200);
comment on column seguridad.bloqueo.motivo_levantamiento is 'Por qué se levantó (SEG-05)';

-- SEG-05: una sesión se revoca una vez, con motivo, y no vuelve; un bloqueo se levanta una vez, por una persona y con
-- motivo (4a: el que vence solo no hace falta levantarlo). Ninguno se borra (la API no tiene permiso de borrar).
create or replace function seguridad.proteger_sesion() returns trigger language plpgsql as $$
begin
  if old.revocada_en is not null then raise exception 'La sesión % ya fue revocada', old.id; end if;
  if new.revocada_en is not null and nullif(btrim(new.motivo_revocacion), '') is null then
    raise exception 'Para revocar la sesión % escriba el motivo', old.id;
  end if;
  if (new.usuario_id, new.metodo, new.ip, new.iniciada_en, new.vence_en) is distinct from
     (old.usuario_id, old.metodo, old.ip, old.iniciada_en, old.vence_en) then
    raise exception 'De una sesión solo se registra su revocación';
  end if;
  return new;
end $$;
drop trigger if exists tg_sesion_proteger on seguridad.sesion_usuario;
create trigger tg_sesion_proteger before update on seguridad.sesion_usuario for each row execute function seguridad.proteger_sesion();

create or replace function seguridad.proteger_bloqueo() returns trigger language plpgsql as $$
begin
  if old.levantado_por is not null then raise exception 'El bloqueo % ya fue levantado', old.id; end if;
  if new.levantado_por is not null then
    perform nucleo.exigir_persona('levantar un bloqueo');
    if nullif(btrim(new.motivo_levantamiento), '') is null then raise exception 'Para levantar el bloqueo % escriba el motivo', old.id; end if;
    new.levantado_por := nucleo.usuario_actual();
    new.hasta := least(coalesce(old.hasta, now()), now());
  end if;
  return new;
end $$;
drop trigger if exists tg_bloqueo_proteger on seguridad.bloqueo;
create trigger tg_bloqueo_proteger before update on seguridad.bloqueo for each row execute function seguridad.proteger_bloqueo();

-- NUC-02 4a: el usuario desactivado pierde sus sesiones abiertas.
create or replace function seguridad.revocar_al_desactivar() returns trigger language plpgsql as $$
begin
  if old.activo and not new.activo then perform seguridad.revocar_sesiones(new.id, 'usuario desactivado'); end if;
  return null;
end $$;
drop trigger if exists tg_usuario_desactivado on nucleo.usuario;
create trigger tg_usuario_desactivado after update of activo on nucleo.usuario for each row execute function seguridad.revocar_al_desactivar();

commit;
