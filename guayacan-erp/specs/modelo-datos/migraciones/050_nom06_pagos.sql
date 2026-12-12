-- GuayacanERP · Migración 050 · NOM-06: preparar y aprobar los pagos de nómina
-- Permisos nomina.preparar_pago (solo contador) y nomina.segunda_aprobacion (solo encargado de finca), decisión del
-- usuario: quien prepara no aprueba y la segunda firma no hace la primera. validar_pago(): el pago aprobado no
-- cambia, solo se pagan liquidaciones aprobadas y la segunda aprobación va después de la primera.
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/050_nom06_pagos.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo) select 'nomina.preparar_pago', 'Preparar los pagos de nómina y registrar su referencia', 'nomina'
where not exists (select 1 from nucleo.permiso where codigo = 'nomina.preparar_pago');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'nomina.preparar_pago'
where r.codigo in ('contador')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);
insert into nucleo.permiso (codigo, nombre, modulo) select 'nomina.segunda_aprobacion', 'Dar la segunda aprobación a los pagos grandes de nómina', 'nomina'
where not exists (select 1 from nucleo.permiso where codigo = 'nomina.segunda_aprobacion');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'nomina.segunda_aprobacion'
where r.codigo in ('encargado_finca')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);

-- NOM-06: validar_pago() con tres reglas nuevas: el pago aprobado no cambia, solo se pagan liquidaciones aprobadas y la
-- segunda aprobación va después de la primera.
create or replace function nomina.validar_pago() returns trigger language plpgsql as $$
declare v_emp_ter bigint; v_neto numeric; v_pagado numeric; v_umbral numeric; v_estado text;
begin
  if tg_op = 'UPDATE' and old.pagado_en is not null then raise exception 'El pago % ya se hizo: no se edita', old.id; end if;
  -- NOM-06: lo aprobado es lo que se paga (valor, medio, liquidación y quién lo preparó no cambian después)
  if tg_op = 'UPDATE' and old.aprobado_por is not null and (new.liquidacion_id, new.medio, new.valor, new.preparado_por)
     is distinct from (old.liquidacion_id, old.medio, old.valor, old.preparado_por) then
    raise exception 'El pago % ya está aprobado: no se cambia; prepare otro', old.id;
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
    if new.aprobado_por = new.preparado_por then raise exception 'Quien prepara el pago no lo aprueba'; end if;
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

commit;
