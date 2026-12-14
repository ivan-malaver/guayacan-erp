-- GuayacanERP · Migración 061 · TER-02: registrar y revocar una autorización de datos
-- terceros.proteger_consentimiento(): la autorización no se edita ni se borra; solo se revoca una vez (POST
-- /consentimientos/{id}/revocar/). Para autorizar otra vez se registra una nueva.
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/061_ter02_consentimiento.sql
\set ON_ERROR_STOP 1
begin;

-- TER-02: la autorización es la evidencia ante la SIC: no se edita ni se borra; solo se revoca, una vez. Para volver
-- a autorizar se registra una nueva.
create or replace function terceros.proteger_consentimiento() returns trigger language plpgsql as $$
begin
  if tg_op = 'DELETE' then raise exception 'Una autorización de datos no se borra: se revoca'; end if;
  if old.revocado_en is not null then
    raise exception 'La autorización % ya fue revocada: para autorizar otra vez se registra una nueva', old.id;
  end if;
  if (new.tercero_id, new.finalidad, new.version_politica, new.otorgado, new.medio, new.evidencia_url, new.otorgado_en)
     is distinct from (old.tercero_id, old.finalidad, old.version_politica, old.otorgado, old.medio, old.evidencia_url, old.otorgado_en) then
    raise exception 'La autorización de datos no se edita: se revoca y se registra una nueva';
  end if;
  return new;
end $$;
drop trigger if exists tg_consentimiento_proteger on terceros.consentimiento_datos;
create trigger tg_consentimiento_proteger before update or delete on terceros.consentimiento_datos for each row execute function terceros.proteger_consentimiento();

commit;
