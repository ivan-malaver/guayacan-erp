-- GuayacanERP · Migración 077 · IA-06: consumo y costo de la IA
-- ia.registrar_consumo() acumula cada llamada por agente, día y modelo; ia.dentro_del_limite() compara lo gastado
-- hoy con el límite diario del agente.
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/077_ia06_consumo.sql
\set ON_ERROR_STOP 1
begin;

-- IA-06 paso 1: el orquestador suma cada llamada al consumo del día del agente y del modelo (una fila por día y modelo).
create or replace function ia.registrar_consumo(p_agente bigint, p_proveedor text, p_modelo text, p_tokens_entrada bigint,
                                                p_tokens_salida bigint, p_costo_usd numeric) returns void language sql as $$
  insert into ia.consumo_ia (agente_id, fecha, proveedor_modelo, modelo, solicitudes, tokens_entrada, tokens_salida, costo_usd)
  values (p_agente, current_date, p_proveedor, p_modelo, 1, p_tokens_entrada, p_tokens_salida, p_costo_usd)
  on conflict (predio_id, agente_id, fecha, modelo) do update
     set solicitudes = ia.consumo_ia.solicitudes + 1, tokens_entrada = ia.consumo_ia.tokens_entrada + excluded.tokens_entrada,
         tokens_salida = ia.consumo_ia.tokens_salida + excluded.tokens_salida, costo_usd = ia.consumo_ia.costo_usd + excluded.costo_usd $$;

-- IA-06 paso 2: antes de llamar al modelo, ¿lo gastado hoy sigue por debajo del límite diario del agente? Sin límite, sí.
create or replace function ia.dentro_del_limite(p_agente bigint) returns boolean language sql stable as $$
  select coalesce((select sum(c.costo_usd) from ia.consumo_ia c where c.agente_id = p_agente and c.fecha = current_date), 0)
         < coalesce((select a.limite_costo_diario_usd from ia.agente a where a.id = p_agente), 'infinity') $$;

commit;
