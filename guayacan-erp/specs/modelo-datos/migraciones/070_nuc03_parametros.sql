-- GuayacanERP · Migración 070 · NUC-03: parámetros con vigencia
-- nucleo.cerrar_vigencia_parametro() cierra la vigencia anterior el día previo al nuevo valor; permiso
-- nucleo.gestionar_parametros (administrador, contador).
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/070_nuc03_parametros.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo) select 'nucleo.gestionar_parametros', 'Registrar valores de parámetros de la finca', 'nucleo'
where not exists (select 1 from nucleo.permiso where codigo = 'nucleo.gestionar_parametros');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'nucleo.gestionar_parametros'
where r.codigo in ('administrador', 'contador')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);

-- NUC-03 paso 4: el valor nuevo cierra la vigencia del anterior (misma finca o nacional, misma clave) el día previo.
create or replace function nucleo.cerrar_vigencia_parametro() returns trigger language plpgsql as $$
begin
  update nucleo.parametro set vigente_hasta = new.vigente_desde - 1
   where clave = new.clave and predio_id is not distinct from new.predio_id and vigente_desde < new.vigente_desde
     and (vigente_hasta is null or vigente_hasta >= new.vigente_desde);
  return new;
end $$;
drop trigger if exists tg_parametro_vigencia on nucleo.parametro;
create trigger tg_parametro_vigencia before insert on nucleo.parametro for each row execute function nucleo.cerrar_vigencia_parametro();

commit;
