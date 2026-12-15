-- GuayacanERP · Migración 067 · RIE-01 y RIE-02: red de riego y riego manual
-- riego.validar_valvula() deja manual la electroválvula sin actuador; riego.preparar_evento() calcula los litros con
-- el caudal y los minutos; permisos riego.configurar (administrador, encargado) y riego.registrar_riego (más
-- operario de granja).
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/067_rie01_rie02_riego.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo) select 'riego.configurar', 'Configurar fuentes, tanques, sistemas y válvulas', 'riego'
where not exists (select 1 from nucleo.permiso where codigo = 'riego.configurar');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'riego.configurar'
where r.codigo in ('administrador', 'encargado_finca')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);
insert into nucleo.permiso (codigo, nombre, modulo) select 'riego.registrar_riego', 'Registrar riegos manuales', 'riego'
where not exists (select 1 from nucleo.permiso where codigo = 'riego.registrar_riego');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'riego.registrar_riego'
where r.codigo in ('administrador', 'encargado_finca', 'operario_granja')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);

-- RIE-01 3a: la electroválvula funciona por su actuador de IoT; mientras no lo tenga queda como manual.
create or replace function riego.validar_valvula() returns trigger language plpgsql as $$
begin
  if new.tipo = 'electrovalvula' and new.actuador_id is null then new.tipo := 'manual'; end if;
  return new;
end $$;
drop trigger if exists tg_valvula_validar on riego.valvula;
create trigger tg_valvula_validar before insert or update on riego.valvula for each row execute function riego.validar_valvula();

-- RIE-02: el fin va después del inicio; si no se midieron, litros = caudal del sistema × minutos. Lo registra quien
-- tiene la sesión.
create or replace function riego.preparar_evento() returns trigger language plpgsql as $$
begin
  if new.fin is not null and new.fin <= new.inicio then raise exception 'El riego debe terminar después de empezar'; end if;
  if new.litros_estimados is null and new.fin is not null then
    select round(s.caudal_l_min * extract(epoch from new.fin - new.inicio) / 60, 1) into new.litros_estimados
    from riego.valvula v join riego.sistema_riego s on s.id = v.sistema_riego_id where v.id = new.valvula_id;
  end if;
  if tg_op = 'INSERT' then new.registrado_por := coalesce(new.registrado_por, nucleo.usuario_actual()); end if;
  return new;
end $$;
drop trigger if exists tg_evento_riego_preparar on riego.evento_riego;
create trigger tg_evento_riego_preparar before insert or update on riego.evento_riego for each row execute function riego.preparar_evento();

commit;
