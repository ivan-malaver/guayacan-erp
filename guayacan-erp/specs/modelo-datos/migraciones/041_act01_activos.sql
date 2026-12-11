-- GuayacanERP · Migración 041 · ACT-01: registrar un activo con su hoja de vida
-- activos.gestionar_activos (administrador) escribe activos y planes de mantenimiento. La base exige fecha y vida
-- útil al activo que se deprecia, un residual entre cero y el valor de compra, y que un activo dado de baja no
-- vuelva a operar.
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/041_act01_activos.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo) select 'activos.gestionar_activos', 'Registrar activos y sus planes de mantenimiento', 'activos'
where not exists (select 1 from nucleo.permiso where codigo = 'activos.gestionar_activos');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'activos.gestionar_activos'
where r.codigo in ('administrador')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);


-- ACT-01: un activo que se deprecia trae valor, fecha y vida útil, y el residual no supera el valor de compra;
-- dado de baja ya no vuelve a operar (1a: deja de depreciarse, lo cuida activos.depreciar_mes())
create or replace function activos.validar_activo() returns trigger language plpgsql as $$
begin
  if new.metodo_depreciacion = 'linea_recta' and new.valor_compra > 0 and (new.vida_util_meses is null or new.vida_util_meses <= 0 or new.fecha_compra is null) then
    raise exception 'El activo % se deprecia: indique fecha de compra y vida útil en meses', new.codigo;
  end if;
  if new.valor_residual < 0 or new.valor_residual > coalesce(new.valor_compra, 0) then
    raise exception 'El valor residual de % va de cero al valor de compra', new.codigo;
  end if;
  if tg_op = 'UPDATE' and old.estado = 'dado_de_baja' and new.estado <> 'dado_de_baja' then
    raise exception 'El activo % fue dado de baja y no vuelve a operar', old.codigo;
  end if;
  return new;
end $$;
drop trigger if exists tg_activo_validar on activos.activo;
create trigger tg_activo_validar before insert or update on activos.activo for each row execute function activos.validar_activo();

commit;
