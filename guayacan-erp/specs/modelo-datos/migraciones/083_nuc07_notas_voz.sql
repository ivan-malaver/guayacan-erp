-- GuayacanERP · Migración 083 · NUC-07: registrar una nota de voz en campo y confirmarla
-- nucleo.preparar_nota_voz() lleva los estados pendiente → interpretada → confirmada o descartada: solo una persona, la
-- que grabó la nota, la confirma o la descarta, y confirmar exige el registro creado. Permisos nucleo.registrar_nota_voz
-- (operario de granja, encargado y administrador) y nucleo.interpretar_nota_voz (administrador: el usuario con que corre
-- el servicio de agentes).
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/083_nuc07_notas_voz.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo)
select v.codigo, v.nombre, 'nucleo' from (values
  ('nucleo.registrar_nota_voz', 'Grabar notas de voz en campo y confirmarlas'),
  ('nucleo.interpretar_nota_voz', 'Escribir la transcripción y el registro propuesto de una nota de voz')) v (codigo, nombre)
where not exists (select 1 from nucleo.permiso where codigo = v.codigo);
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on (r.codigo, p.codigo) in (
  ('operario_granja', 'nucleo.registrar_nota_voz'), ('encargado_finca', 'nucleo.registrar_nota_voz'),
  ('administrador', 'nucleo.registrar_nota_voz'), ('administrador', 'nucleo.interpretar_nota_voz'))
where not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);

-- NUC-07: la IA propone y una persona decide. La nota nace pendiente; al llegar la transcripción o la propuesta pasa a
-- interpretada (3a: sin propuesta también); solo quien la grabó la confirma (con el registro ya creado) o la descarta.
create or replace function nucleo.preparar_nota_voz() returns trigger language plpgsql as $$
begin
  if tg_op = 'INSERT' then
    perform nucleo.exigir_funcion('notas_voz');
    new.usuario_id := coalesce(nucleo.usuario_actual(), new.usuario_id);  -- cada quien graba sus propias notas
    if new.estado <> 'pendiente' or new.registro_tabla is not null or new.registro_id is not null then
      raise exception 'La nota de voz nace pendiente: se confirma después de interpretarla';
    end if;
    return new;
  end if;
  if old.estado in ('confirmada', 'descartada') then
    raise exception 'La nota de voz ya está %', old.estado;
  end if;
  if (new.usuario_id, new.audio_url, new.duracion_seg, new.id_cliente, new.capturado_en, new.dispositivo_captura_id)
     is distinct from (old.usuario_id, old.audio_url, old.duracion_seg, old.id_cliente, old.capturado_en, old.dispositivo_captura_id) then
    raise exception 'De una nota de voz solo cambian la transcripción, la interpretación y su estado';
  end if;
  if new.estado in ('confirmada', 'descartada') then
    perform nucleo.exigir_persona(case new.estado when 'confirmada' then 'confirmar una nota de voz' else 'descartar una nota de voz' end);
    if new.usuario_id <> nucleo.usuario_actual() then
      raise exception 'Solo quien grabó la nota de voz la confirma o la descarta';
    end if;
  end if;
  if new.estado = 'confirmada' then
    if old.estado <> 'interpretada' then
      raise exception 'Solo se confirma una nota de voz interpretada (está %)', old.estado;
    end if;
    if new.registro_tabla is null or new.registro_id is null then
      raise exception 'La nota de voz no trae un registro propuesto: regístrelo a mano o descártela';
    end if;
  elsif new.registro_tabla is not null or new.registro_id is not null then
    raise exception 'El registro de una nota de voz solo se fija al confirmarla';
  elsif new.estado = 'pendiente' and old.estado = 'interpretada' then
    raise exception 'Una nota de voz interpretada no vuelve a pendiente';
  elsif new.estado = 'pendiente' and (new.transcripcion is not null or new.interpretacion is not null) then
    new.estado := 'interpretada';
  end if;
  return new;
end $$;
drop trigger if exists tg_nota_voz_preparar on nucleo.nota_voz;
create trigger tg_nota_voz_preparar before insert or update on nucleo.nota_voz for each row execute function nucleo.preparar_nota_voz();

commit;
