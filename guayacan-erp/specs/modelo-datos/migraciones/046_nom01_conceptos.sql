-- GuayacanERP · Migración 046 · NOM-01: configurar conceptos y tarifas de nómina
-- nomina.configurar (administrador, contador) escribe los conceptos. Los que usan la prenómina y la liquidación no
-- cambian de código ni se desactivan; un concepto con novedades no cambia de tipo ni de base.
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/046_nom01_conceptos.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo) select 'nomina.configurar', 'Configurar los conceptos de nómina', 'nomina'
where not exists (select 1 from nucleo.permiso where codigo = 'nomina.configurar');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'nomina.configurar'
where r.codigo in ('administrador', 'contador')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);


-- NOM-01: los conceptos que usan las reglas (prenómina y liquidación) no cambian de código ni se apagan; un concepto ya
-- usado en novedades no cambia de tipo ni de base (se crea otro). Las tarifas van en parámetros con vigencia (NUC-03).
create or replace function nomina.proteger_concepto() returns trigger language plpgsql as $$
begin
  if old.codigo in ('SALARIO', 'AUX_TRANSPORTE', 'JORNAL', 'DESTAJO', 'SALUD_EMP', 'PENSION_EMP') and (new.codigo <> old.codigo or not new.activo) then
    raise exception 'El concepto % lo usan la prenómina y la liquidación: no cambia de código ni se desactiva', old.codigo;
  end if;
  if (new.tipo, new.base) is distinct from (old.tipo, old.base) and exists (select 1 from nomina.novedad where concepto_id = old.id) then
    raise exception 'El concepto % ya tiene novedades: no cambia de tipo ni de base; cree otro concepto', old.codigo;
  end if;
  return new;
end $$;
drop trigger if exists tg_concepto_nomina_proteger on nomina.concepto_nomina;
create trigger tg_concepto_nomina_proteger before update on nomina.concepto_nomina for each row execute function nomina.proteger_concepto();

commit;
