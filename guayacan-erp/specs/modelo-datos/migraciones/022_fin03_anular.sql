-- GuayacanERP · Migración 022 · FIN-03: anular un comprobante
-- Anular exige motivo también al descartar un borrador (antes solo se pedía al anular uno contabilizado) y solo lo hace
-- una persona. Permiso finanzas.anular_comprobante para el contador y el administrador (la API lo exige).
-- La nota contable que corrige no necesita nada nuevo: es un comprobante nota_contable (origen = el corregido) por FIN-02.
-- Para bases cargadas con esquema_postgresql.sql y datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/022_fin03_anular.sql
\set ON_ERROR_STOP 1
begin;

create or replace function finanzas.proteger_comprobante() returns trigger language plpgsql as $$
begin
  if tg_op = 'DELETE' then
    if old.estado <> 'borrador' then raise exception 'El comprobante % no se puede borrar; anúlelo', old.numero; end if;
    return old;
  end if;
  if tg_op = 'UPDATE' and old.estado = 'anulado' then raise exception 'El comprobante % está anulado', old.numero; end if;
  if tg_op = 'UPDATE' and old.estado = 'contabilizado' then
    if new.estado <> 'anulado' or new.motivo_anulacion is null then
      raise exception 'El comprobante % está contabilizado: solo se puede anular indicando el motivo', old.numero;
    end if;
    if (to_jsonb(new) - array['estado', 'motivo_anulacion', 'actualizado_en']) <> (to_jsonb(old) - array['estado', 'motivo_anulacion', 'actualizado_en']) then
      raise exception 'Solo se pueden cambiar el estado y el motivo de anulación de un comprobante contabilizado';
    end if;
  end if;
  if new.estado in ('contabilizado', 'anulado') and not finanzas.periodo_abierto(new.predio_id, new.fecha) then
    raise exception 'El periodo %-% está cerrado o no existe', extract(year from new.fecha), extract(month from new.fecha);
  end if;
  if new.estado = 'contabilizado' and (tg_op = 'INSERT' or old.estado = 'borrador') then
    perform nucleo.exigir_persona('contabilizar comprobantes');  -- FIN-02: el asistente contable propone, una persona contabiliza
    new.contabilizado_en := now(); new.aprobado_por := coalesce(new.aprobado_por, nucleo.usuario_actual());
  end if;
  if new.estado = 'anulado' and (tg_op = 'INSERT' or old.estado <> 'anulado') then  -- FIN-03: borrador o contabilizado
    perform nucleo.exigir_persona('anular comprobantes');
    if nullif(btrim(new.motivo_anulacion), '') is null then raise exception 'Indique el motivo para anular el comprobante %', new.numero; end if;
  end if;
  return new;
end $$;

insert into nucleo.permiso (codigo, nombre, modulo)
select 'finanzas.anular_comprobante', 'Anular comprobantes', 'finanzas'
where not exists (select 1 from nucleo.permiso where codigo = 'finanzas.anular_comprobante');

insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'finanzas.anular_comprobante'
where r.codigo in ('administrador', 'contador')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);

commit;
