-- GuayacanERP · Migración 051 · NOM-06: una firma por persona y por pago
-- nomina.firmar_pago() firma la primera o la segunda aprobación con quien llama y rechaza firmar dos veces (antes,
-- otra persona con el permiso sobrescribía al primer aprobador). validar_pago(): una firma puesta no cambia y el
-- mensaje de 2a dice que se necesitan dos personas.
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/051_nom06_firmas.sql
\set ON_ERROR_STOP 1
begin;

create or replace function nomina.validar_pago() returns trigger language plpgsql as $$
declare v_emp_ter bigint; v_neto numeric; v_pagado numeric; v_umbral numeric; v_estado text;
begin
  if tg_op = 'UPDATE' and old.pagado_en is not null then raise exception 'El pago % ya se hizo: no se edita', old.id; end if;
  -- NOM-06: lo aprobado es lo que se paga (valor, medio, liquidación y quién lo preparó no cambian después)
  if tg_op = 'UPDATE' and old.aprobado_por is not null and (new.liquidacion_id, new.medio, new.valor, new.preparado_por)
     is distinct from (old.liquidacion_id, old.medio, old.valor, old.preparado_por) then
    raise exception 'El pago % ya está aprobado: no se cambia; prepare otro', old.id;
  end if;
  if tg_op = 'UPDATE' and ((old.aprobado_por is not null and new.aprobado_por is distinct from old.aprobado_por)
     or (old.segunda_aprobacion_por is not null and new.segunda_aprobacion_por is distinct from old.segunda_aprobacion_por)) then
    raise exception 'El pago % ya tiene esa aprobación: una firma puesta no se cambia', old.id;
  end if;
  select e.tercero_id, l.neto, l.estado into v_emp_ter, v_neto, v_estado from nomina.liquidacion l join terceros.empleado e on e.id = l.empleado_id where l.id = new.liquidacion_id;
  if tg_op = 'INSERT' and v_estado <> 'aprobada' then  -- NOM-06: se paga lo que aprobó el cierre (NOM-05)
    raise exception 'Solo se pagan liquidaciones aprobadas (periodo cerrado): esta está %', v_estado;
  end if;
  if new.segunda_aprobacion_por is not null and new.aprobado_por is null then
    raise exception 'La segunda aprobación va después de la primera';
  end if;
  select coalesce(sum(valor), 0) into v_pagado from nomina.pago_nomina where liquidacion_id = new.liquidacion_id and id is distinct from new.id;
  if v_pagado + new.valor > v_neto then raise exception 'El pago supera el neto de la liquidación (% de %)', v_pagado + new.valor, v_neto; end if;
  if nucleo.tercero_de_usuario(new.preparado_por) = v_emp_ter then raise exception 'Nadie prepara su propio pago'; end if;
  if (tg_op = 'INSERT' and new.aprobado_por is not null) or (tg_op = 'UPDATE' and new.aprobado_por is distinct from old.aprobado_por)
     or (tg_op = 'INSERT' and new.segunda_aprobacion_por is not null) or (tg_op = 'UPDATE' and new.segunda_aprobacion_por is distinct from old.segunda_aprobacion_por) then
    perform nucleo.exigir_persona('aprobar pagos');
  end if;
  if new.aprobado_por is not null then
    if new.aprobado_por = new.preparado_por then raise exception 'Quien prepara el pago no lo aprueba: se necesitan dos personas'; end if;
    if nucleo.tercero_de_usuario(new.aprobado_por) = v_emp_ter then raise exception 'Nadie aprueba su propio pago'; end if;
  end if;
  if new.segunda_aprobacion_por is not null and (new.segunda_aprobacion_por in (new.preparado_por, new.aprobado_por)
     or nucleo.tercero_de_usuario(new.segunda_aprobacion_por) = v_emp_ter) then
    raise exception 'La segunda aprobación la da una tercera persona distinta';
  end if;
  if new.pagado_en is not null then
    perform nucleo.exigir_persona('registrar pagos');
    if new.aprobado_por is null then raise exception 'El pago no está aprobado'; end if;
    v_umbral := nucleo.parametro_valor('monto_doble_aprobacion');
    if v_umbral is not null and new.valor > v_umbral and new.segunda_aprobacion_por is null then
      raise exception 'Pagos mayores a % necesitan segunda aprobación', v_umbral;
    end if;
  end if;
  return new;
end $$;

-- NOM-06: firma quien llama (primera o segunda aprobación). Firmar dos veces se rechaza en vez de pasar en silencio
-- (misma persona) o de sobrescribir al primero (otra persona con el permiso).
create or replace function nomina.firmar_pago(p_pago bigint, p_segunda boolean) returns void language plpgsql as $$
declare v_pago nomina.pago_nomina;
begin
  select * into v_pago from nomina.pago_nomina where id = p_pago for update;
  if v_pago.id is null then raise exception 'No hay pago %', p_pago; end if;
  if (case when p_segunda then v_pago.segunda_aprobacion_por else v_pago.aprobado_por end) is not null then
    raise exception 'El pago % ya tiene la % aprobación', p_pago, case when p_segunda then 'segunda' else 'primera' end;
  end if;
  if p_segunda then
    update nomina.pago_nomina set segunda_aprobacion_por = nucleo.usuario_actual() where id = p_pago;
  else
    update nomina.pago_nomina set aprobado_por = nucleo.usuario_actual() where id = p_pago;
  end if;
end $$;
comment on function nomina.firmar_pago(bigint, boolean) is 'NOM-06: primera o segunda aprobación de un pago por quien llama; una sola vez cada una';

commit;
