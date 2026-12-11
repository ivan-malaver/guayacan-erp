-- GuayacanERP · Migración 042 · ACT-02: registrar el uso de un activo
-- activos.registrar_uso (administrador, encargado, operario). La base solo acepta uso de un activo que opera, con
-- horas o kilómetros, y lo registrado no se edita (el horómetro ya lo sumó activos.sumar_uso()).
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/042_act02_uso_activo.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo) select 'activos.registrar_uso', 'Registrar el uso de los equipos y los repuestos de su mantenimiento', 'activos'
where not exists (select 1 from nucleo.permiso where codigo = 'activos.registrar_uso');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'activos.registrar_uso'
where r.codigo in ('administrador', 'encargado_finca', 'operario_granja')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);


-- ACT-02: el uso se registra sobre un activo que opera, con horas o kilómetros; lo registrado no se edita (el horómetro
-- ya lo sumó activos.sumar_uso())
create or replace function activos.validar_uso() returns trigger language plpgsql as $$
declare v_estado text;
begin
  select estado into v_estado from activos.activo where id = new.activo_id;
  if v_estado in ('dado_de_baja', 'danado') then raise exception 'El activo está % y no registra uso', v_estado; end if;
  if new.horas + new.km <= 0 then raise exception 'El uso lleva horas o kilómetros'; end if;
  return new;
end $$;
drop trigger if exists tg_uso_activo_validar on activos.uso_activo;
create trigger tg_uso_activo_validar before insert on activos.uso_activo for each row execute function activos.validar_uso();
drop trigger if exists tg_uso_activo_inmutable on activos.uso_activo;
create trigger tg_uso_activo_inmutable before update or delete on activos.uso_activo for each row execute function nucleo.impedir_cambio();

commit;
