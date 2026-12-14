-- GuayacanERP · Migración 060 · TER-01: registrar un tercero
-- Permiso terceros.gestionar (administrador, contador y vendedor; decisión del usuario). terceros.validar_tercero():
-- nombres o razón social, dígito de verificación del NIT (lo calcula si falta) y, sin autorización de datos
-- vigente, la persona natural que no es empleado se guarda sin teléfono, correo ni WhatsApp (decisión del usuario).
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/060_ter01_tercero.sql
\set ON_ERROR_STOP 1
begin;

insert into nucleo.permiso (codigo, nombre, modulo) select 'terceros.gestionar', 'Registrar terceros, clientes y proveedores', 'terceros'
where not exists (select 1 from nucleo.permiso where codigo = 'terceros.gestionar');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'terceros.gestionar'
where r.codigo in ('administrador', 'contador', 'vendedor')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);

-- TER-01: una ficha usable. La persona natural tiene nombres y la empresa razón social; el NIT trae su dígito de
-- verificación (DIAN, módulo 11; si no llega, lo calcula). 2a: el contacto de una persona sin autorización de datos
-- vigente no se guarda (Ley 1581); el empleado queda exento porque su contacto se justifica en el contrato laboral.
create or replace function terceros.validar_tercero() returns trigger language plpgsql as $$
declare v_pesos int[] := array[3, 7, 13, 17, 19, 23, 29, 37, 41, 43, 47, 53, 59, 67, 71]; v_suma int := 0; v_dv int;
begin
  if new.tipo_persona = 'natural' and nullif(btrim(new.nombres), '') is null then raise exception 'La persona natural necesita sus nombres'; end if;
  if new.tipo_persona = 'juridica' and nullif(btrim(new.razon_social), '') is null then raise exception 'La empresa necesita su razón social'; end if;
  if new.tipo_documento = 'NIT' then
    if new.numero_documento !~ '^[0-9]{6,15}$' then
      raise exception 'El NIT % debe tener solo números, sin el dígito de verificación', new.numero_documento;
    end if;
    for i in 1..length(new.numero_documento) loop
      v_suma := v_suma + substr(new.numero_documento, length(new.numero_documento) - i + 1, 1)::int * v_pesos[i];
    end loop;
    v_dv := v_suma % 11;
    if v_dv > 1 then v_dv := 11 - v_dv; end if;
    if new.digito_verificacion is null then
      new.digito_verificacion := v_dv::text;
    elsif new.digito_verificacion <> v_dv::text then
      raise exception 'El dígito de verificación del NIT % es %, no %', new.numero_documento, v_dv, new.digito_verificacion;
    end if;
  end if;
  if new.tipo_persona = 'natural' and not new.es_empleado and coalesce(new.telefono, new.correo::text, new.whatsapp) is not null
     and not exists (select 1 from terceros.consentimiento_datos c where c.tercero_id = new.id and c.otorgado and c.revocado_en is null) then
    new.telefono := null; new.correo := null; new.whatsapp := null;
  end if;
  return new;
end $$;
drop trigger if exists tg_tercero_validar on terceros.tercero;
create trigger tg_tercero_validar before insert or update on terceros.tercero for each row execute function terceros.validar_tercero();

commit;
