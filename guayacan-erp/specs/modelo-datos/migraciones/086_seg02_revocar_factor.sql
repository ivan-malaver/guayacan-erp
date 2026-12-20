-- GuayacanERP · Migración 086 · SEG-02 5a: revocar el doble factor de quien perdió el celular
-- seguridad.revocar_factores() desactiva el TOTP y los códigos de respaldo de la persona y cierra sus sesiones; al volver a
-- entrar inscribe un factor nuevo. Solo una persona, y solo para quien tiene un rol en la finca de la sesión. Permiso
-- seguridad.revocar_factor (administrador).
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/086_seg02_revocar_factor.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo) select 'seguridad.revocar_factor', 'Revocar el doble factor de una persona que perdió el celular', 'seguridad'
where not exists (select 1 from nucleo.permiso where codigo = 'seguridad.revocar_factor');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'seguridad.revocar_factor'
where r.codigo in ('administrador')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);

-- SEG-02 5a: perdió el celular. Se apagan su TOTP y sus códigos de respaldo y se cierran sus sesiones; al entrar de nuevo
-- inscribe un factor nuevo. Solo una persona lo hace, y solo con quien trabaja en la finca de la sesión.
create or replace function seguridad.revocar_factores(p_usuario bigint) returns integer language plpgsql as $$
declare v_n integer;
begin
  perform nucleo.exigir_persona('revocar el doble factor');
  if not exists (select 1 from nucleo.usuario_rol where usuario_id = p_usuario) then
    raise exception 'La persona % no trabaja en esta finca', p_usuario;
  end if;
  update seguridad.factor_autenticacion set activo = false where usuario_id = p_usuario and activo;
  get diagnostics v_n = row_count;
  if v_n = 0 then raise exception 'La persona no tiene doble factor activo'; end if;
  perform seguridad.revocar_sesiones(p_usuario, 'doble factor revocado');
  return v_n;
end $$;

commit;
