-- GuayacanERP · Migración 085 · NUC-10: llaves de API B2B y webhooks
-- nucleo.autenticar_llave_api() corre como dueña de la base (security definer): el cliente B2B llega sin sesión y la
-- seguridad por filas no dejaría encontrar su llave. Rechaza la IP bloqueada y, con la llave válida, fija la finca de
-- la llave para el resto de la petición. Sigue devolviendo el tercero (o null).
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/085_nuc10_llaves_api.sql
\set ON_ERROR_STOP 1
begin;

-- NUC-10 paso 3: el cliente B2B llega sin sesión. 3a vencida o revocada: null (401); 3b la llave señuelo bloquea la IP y
-- alerta; una IP bloqueada no entra. Con la llave válida queda fijada la finca de la llave para la petición.
create or replace function nucleo.autenticar_llave_api(p_prefijo text, p_hash text, p_ip inet) returns bigint language plpgsql
security definer set search_path = pg_catalog, nucleo, seguridad, public as $$
declare v nucleo.llave_api;
begin
  if exists (select 1 from seguridad.senuelo where tipo = 'llave_api' and valor = p_prefijo and activo) then
    insert into seguridad.alerta_seguridad (tipo, severidad, fuente, ip, predio_id, detalle)
    values ('senuelo', 'critica', 'api', p_ip, nucleo.predio_actual(), jsonb_build_object('llave', p_prefijo));
    insert into seguridad.bloqueo (tipo, ip, motivo, hasta) values ('ip', p_ip::cidr, 'Usó una llave señuelo', now() + interval '24 hours');
    return null;
  end if;
  if seguridad.ip_bloqueada(p_ip) then return null; end if;
  select * into v from nucleo.llave_api where prefijo = p_prefijo and hash_llave = p_hash and activa and vence_en > current_date;
  if v.id is null then return null; end if;
  perform set_config('app.predio_id', v.predio_id::text, true);
  if not nucleo.funcion_activa('api_b2b') then return null; end if;  -- apagada la función, ninguna llave sirve
  update nucleo.llave_api set ultimo_uso = now() where id = v.id;
  return v.tercero_id;
end $$;

commit;
