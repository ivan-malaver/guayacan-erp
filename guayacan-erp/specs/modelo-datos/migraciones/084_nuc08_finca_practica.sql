-- GuayacanERP · Migración 084 · NUC-08: practicar en la finca de aprendizaje
-- nucleo.predios_del_usuario() dice cuál finca es de práctica (la app pinta la franja de aviso) y oculta la de práctica
-- con modo_aprendiz apagado: no sale en el selector ni se entra con X-Predio. La finca de práctica recibe sus propias
-- funciones (copia de las de la finca real, con modo_aprendiz encendido). El instructor consulta la auditoría para revisar
-- lo que hizo cada estudiante (nucleo.ver_auditoria).
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/084_nuc08_finca_practica.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'nucleo.ver_auditoria'
where r.codigo = 'instructor'
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);

-- La finca de práctica funciona como la real: las mismas funciones, y modo_aprendiz encendido
insert into nucleo.funcionalidad (predio_id, codigo, descripcion, fase, requiere_equipo, activa)
select fp.id, f.codigo, f.descripcion, f.fase, f.requiere_equipo, f.activa or f.codigo = 'modo_aprendiz'
from nucleo.predio fp
cross join nucleo.funcionalidad f
where fp.es_practica
  and f.predio_id = (select min(p.id) from nucleo.predio p join nucleo.funcionalidad x on x.predio_id = p.id where not p.es_practica)
  and not exists (select 1 from nucleo.funcionalidad y where y.predio_id = fp.id and y.codigo = f.codigo);

-- Cambia lo que devuelve (es_practica): hay que borrarla y crearla de nuevo
drop function if exists nucleo.predios_del_usuario(bigint);
-- Fincas a las que puede entrar un usuario (para elegir finca al iniciar sesión; salta la RLS a propósito). NUC-08: la de
-- práctica solo con modo_aprendiz encendido en ella.
create function nucleo.predios_del_usuario(p_usuario bigint)
returns table (predio_id bigint, nombre varchar, rol varchar, es_practica boolean) language sql stable security definer set search_path = pg_catalog, nucleo as $$
  select p.id, p.nombre, r.codigo, p.es_practica from nucleo.usuario_rol ur join nucleo.predio p on p.id = ur.predio_id join nucleo.rol r on r.id = ur.rol_id
  where ur.usuario_id = p_usuario
    and (not p.es_practica or exists (select 1 from nucleo.funcionalidad f where f.predio_id = p.id and f.codigo = 'modo_aprendiz' and f.activa))
  order by p.nombre $$;
grant execute on function nucleo.predios_del_usuario(bigint) to guayacan_app;

commit;
