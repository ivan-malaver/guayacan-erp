-- GuayacanERP · Migración 016 · ADO-10: permiso propio para pagarle al adoptante su saldo
-- Aprobar una liquidación (adopcion.aprobar_liquidacion) y pagar el saldo que deja (adopcion.pagar_liquidacion) son
-- permisos distintos: el contador paga sin poder aprobar. La API lo exige con requiere('adopcion.pagar_liquidacion').
-- Para bases cargadas con apendice_a_adopcion.sql anterior. Una base nueva no la necesita: el apéndice ya trae el permiso.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/016_ado10_permiso_pagar_liquidacion.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo)
select 'adopcion.pagar_liquidacion', 'Pagar al adoptante su saldo a favor', 'adopcion'
where not exists (select 1 from nucleo.permiso where codigo = 'adopcion.pagar_liquidacion');

insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'adopcion.pagar_liquidacion'
where r.codigo in ('administrador', 'contador')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);

commit;
