-- GuayacanERP · Migración 074 · NUC-01: finca, zonas y mapa
-- Siembra EPSG 9377 (CTM12) en spatial_ref_sys si falta; nucleo.validar_zona() rechaza polígonos inválidos; permiso
-- nucleo.configurar_finca (administrador).
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/074_nuc01_finca_zonas.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo) select 'nucleo.configurar_finca', 'Configurar la finca, sus zonas y el mapa', 'nucleo'
where not exists (select 1 from nucleo.permiso where codigo = 'nucleo.configurar_finca');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'nucleo.configurar_finca'
where r.codigo in ('administrador')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);

-- NUC-01: CTM12 (EPSG 9377), el sistema oficial de Colombia en que se guardan predios y zonas. PostGIS no siempre lo trae
-- en spatial_ref_sys y sin él no se puede pasar a grados (EPSG 4326) para el mapa.
insert into spatial_ref_sys (srid, auth_name, auth_srid, srtext, proj4text) values (9377, 'EPSG', 9377,
  'PROJCS["MAGNA-SIRGAS / Origen-Nacional",GEOGCS["MAGNA-SIRGAS",DATUM["Marco_Geocentrico_Nacional_de_Referencia",SPHEROID["GRS 1980",6378137,298.257222101],TOWGS84[0,0,0,0,0,0,0]],PRIMEM["Greenwich",0],UNIT["degree",0.0174532925199433]],PROJECTION["Transverse_Mercator"],PARAMETER["latitude_of_origin",4],PARAMETER["central_meridian",-73],PARAMETER["scale_factor",0.9992],PARAMETER["false_easting",5000000],PARAMETER["false_northing",2000000],UNIT["metre",1],AUTHORITY["EPSG","9377"]]',
  '+proj=tmerc +lat_0=4 +lon_0=-73 +k=0.9992 +x_0=5000000 +y_0=2000000 +ellps=GRS80 +towgs84=0,0,0,0,0,0,0 +units=m +no_defs')
on conflict (srid) do nothing;
-- NUC-01 paso 4: el polígono de la zona debe ser válido (sin autointersecciones). 2a: sin polígono se guarda igual y
-- queda pendiente de dibujar.
create or replace function nucleo.validar_zona() returns trigger language plpgsql as $$
begin
  if new.geometria is not null and not st_isvalid(new.geometria) then
    raise exception 'El polígono de la zona % no es válido: %', new.codigo, st_isvalidreason(new.geometria);
  end if;
  return new;
end $$;
drop trigger if exists tg_zona_validar on nucleo.zona;
create trigger tg_zona_validar before insert or update of geometria on nucleo.zona for each row execute function nucleo.validar_zona();

commit;
