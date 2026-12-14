-- GuayacanERP · Migración 058 · PER-08: registrar disponibilidad y ausencias
-- Permiso personal.registrar_ausencia (administrador y encargado de finca; decisión del usuario). Quien registra la
-- ausencia la aprueba; si cae sobre turnos ya programados, la API avisa con personal.ausencia_con_turnos.
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/058_per08_ausencias.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo) select 'personal.registrar_ausencia', 'Registrar ausencias (vacaciones, permisos, incapacidades)', 'personal'
where not exists (select 1 from nucleo.permiso where codigo = 'personal.registrar_ausencia');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'personal.registrar_ausencia'
where r.codigo in ('administrador', 'encargado_finca')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);


commit;
