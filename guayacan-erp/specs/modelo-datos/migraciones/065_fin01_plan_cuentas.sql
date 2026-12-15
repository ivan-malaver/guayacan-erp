-- GuayacanERP · Migración 065 · FIN-01: plan de cuentas y centros de costo
-- Columna activa en finanzas.cuenta_contable (1a: se desactiva en vez de borrar), finanzas.validar_cuenta() para
-- subcuentas, finanzas.validar_movimiento_cuenta() (solo cuentas activas que aceptan movimiento reciben líneas) y
-- permiso finanzas.configurar_plan (administrador, contador).
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/065_fin01_plan_cuentas.sql
\set ON_ERROR_STOP 1
begin;

alter table finanzas.cuenta_contable add column if not exists activa boolean not null default true;
comment on column finanzas.cuenta_contable.activa is 'Falso = desactivada: conserva sus movimientos pero no recibe nuevos (FIN-01 1a)';
insert into nucleo.permiso (codigo, nombre, modulo) select 'finanzas.configurar_plan', 'Configurar el plan de cuentas y los centros de costo', 'finanzas'
where not exists (select 1 from nucleo.permiso where codigo = 'finanzas.configurar_plan');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'finanzas.configurar_plan'
where r.codigo in ('administrador', 'contador')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);

-- FIN-01: una subcuenta empieza con el código de su cuenta superior y queda un nivel más abajo (la base lo calcula).
-- 1a: la cuenta con movimientos no se borra (la llave foránea lo impide): se desactiva.
create or replace function finanzas.validar_cuenta() returns trigger language plpgsql as $$
declare v_padre finanzas.cuenta_contable;
begin
  if new.padre_id is not null then
    select * into v_padre from finanzas.cuenta_contable where id = new.padre_id;
    if new.codigo not like v_padre.codigo || '_%' then
      raise exception 'La subcuenta % debe empezar con el código de su cuenta superior %', new.codigo, v_padre.codigo;
    end if;
    new.nivel := v_padre.nivel + 1;
  end if;
  return new;
end $$;
drop trigger if exists tg_cuenta_contable_validar on finanzas.cuenta_contable;
create trigger tg_cuenta_contable_validar before insert or update on finanzas.cuenta_contable for each row execute function finanzas.validar_cuenta();

-- FIN-01: solo las cuentas activas que aceptan movimiento reciben líneas.
create or replace function finanzas.validar_movimiento_cuenta() returns trigger language plpgsql as $$
begin
  if not exists (select 1 from finanzas.cuenta_contable where id = new.cuenta_id and acepta_movimiento and activa) then
    raise exception 'La cuenta % no recibe movimientos: está desactivada o no es auxiliar',
      (select codigo from finanzas.cuenta_contable where id = new.cuenta_id);
  end if;
  return new;
end $$;
drop trigger if exists tg_movimiento_contable_cuenta on finanzas.movimiento_contable;
create trigger tg_movimiento_contable_cuenta before insert or update of cuenta_id on finanzas.movimiento_contable for each row execute function finanzas.validar_movimiento_cuenta();

commit;
