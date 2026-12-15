-- GuayacanERP · Migración 064 · AGD-01 y AGD-02: permisos de agenda
-- agenda.gestionar_recursos (administrador) para configurar recursos y agenda.agendar (administrador, encargado de
-- finca, vendedor) para las citas.
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/064_agd01_agd02_permisos.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo) select 'agenda.gestionar_recursos', 'Configurar recursos agendables', 'agenda'
where not exists (select 1 from nucleo.permiso where codigo = 'agenda.gestionar_recursos');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'agenda.gestionar_recursos'
where r.codigo in ('administrador')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);
insert into nucleo.permiso (codigo, nombre, modulo) select 'agenda.agendar', 'Agendar, mover y cancelar citas en recursos', 'agenda'
where not exists (select 1 from nucleo.permiso where codigo = 'agenda.agendar');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'agenda.agendar'
where r.codigo in ('administrador', 'encargado_finca', 'vendedor')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);


commit;
