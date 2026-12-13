-- GuayacanERP · Migración 053 · NOM-08: transmitir la nómina electrónica
-- Permiso nomina.transmitir (solo contador). nomina.validar_documento_electronico() exige persona y liquidación pagada,
-- un documento vigente por liquidación (de ajuste si el anterior fue rechazado) y no deja cambiar lo que la DIAN ya
-- aceptó o rechazó. nomina.preparar_documentos() crea los que faltan en el periodo. Decisiones del usuario: solo
-- liquidaciones pagadas, envío como VTA-06, retransmitir crea ajuste para los rechazados.
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/053_nom08_nomina_electronica.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo) select 'nomina.transmitir', 'Transmitir la nómina electrónica a la DIAN', 'nomina'
where not exists (select 1 from nucleo.permiso where codigo = 'nomina.transmitir');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'nomina.transmitir'
where r.codigo in ('contador')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);

create or replace function nomina.validar_documento_electronico() returns trigger language plpgsql as $$
begin
  if tg_op = 'UPDATE' then
    if old.estado in ('aceptado', 'rechazado') then
      raise exception 'El documento de nómina electrónica ya fue % por la DIAN y no cambia: corrija con una nota de ajuste', old.estado;
    end if;
    return new;
  end if;
  perform nucleo.exigir_funcion('nomina_electronica');
  if (select regimen_tributario from nucleo.predio where id = nucleo.predio_actual()) = 'por_definir' then
    raise exception 'Defina el régimen tributario del empleador antes de transmitir nómina electrónica';
  end if;
  perform nucleo.exigir_persona('transmitir la nómina electrónica');
  if (select estado from nomina.liquidacion where id = new.liquidacion_id) is distinct from 'pagada' then
    raise exception 'Solo se transmite la nómina electrónica de liquidaciones pagadas: registre primero los pagos (NOM-06)';
  end if;
  if exists (select 1 from nomina.documento_nomina_electronica where liquidacion_id = new.liquidacion_id and estado <> 'rechazado') then
    raise exception 'La liquidación ya tiene un documento de nómina electrónica vigente';
  end if;
  new.tipo := case when exists (select 1 from nomina.documento_nomina_electronica where liquidacion_id = new.liquidacion_id)
                   then 'ajuste' else 'individual' end;
  return new;
end $$;
drop trigger if exists tg_documento_nomina_validar on nomina.documento_nomina_electronica;
create trigger tg_documento_nomina_validar before insert or update on nomina.documento_nomina_electronica for each row execute function nomina.validar_documento_electronico();

create or replace function nomina.preparar_documentos(p_periodo bigint) returns integer language plpgsql as $$
declare v_n integer;
begin
  insert into nomina.documento_nomina_electronica (liquidacion_id, proveedor)
  select l.id, 'proveedor_tecnologico' from nomina.liquidacion l
  where l.periodo_id = p_periodo
    and not exists (select 1 from nomina.documento_nomina_electronica d where d.liquidacion_id = l.id and d.estado <> 'rechazado')
  order by l.id;
  get diagnostics v_n = row_count;
  return v_n;
end $$;
comment on function nomina.preparar_documentos(bigint) is 'NOM-08: crea los documentos de nómina electrónica que faltan en el periodo (de ajuste si el anterior fue rechazado)';

commit;
