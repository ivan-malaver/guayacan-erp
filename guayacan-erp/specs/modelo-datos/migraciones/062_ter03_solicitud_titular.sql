-- GuayacanERP · Migración 062 · TER-03: solicitud del titular de datos
-- Tabla terceros.solicitud_titular (plazo legal, cierre por persona con respuesta), terceros.registros_del_titular()
-- para el informe, terceros.anonimizar() que conserva nombre y documento si hay registros legales, y permiso
-- terceros.atender_titular (administrador).
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/062_ter03_solicitud_titular.sql
\set ON_ERROR_STOP 1
begin;

create table if not exists terceros.solicitud_titular (
    id bigint generated always as identity primary key,
    predio_id bigint not null default nucleo.predio_actual(),
    tercero_id bigint not null,
    tipo text not null constraint ck_solicitud_titular_tipo check (tipo in ('consulta', 'rectificacion', 'supresion')),
    detalle text not null,
    recibida_en date not null default current_date,
    vence_en date,
    respuesta text,
    cerrada_en timestamptz,
    atendida_por bigint,
    creado_en timestamptz not null default now(),
    actualizado_en timestamptz not null default now(),
    unique (predio_id, id)
);
alter table terceros.solicitud_titular drop constraint if exists fk_solicitud_titular_predio;
alter table terceros.solicitud_titular add constraint fk_solicitud_titular_predio foreign key (predio_id) references nucleo.predio(id);
alter table terceros.solicitud_titular drop constraint if exists fk_solicitud_titular_tercero_id;
alter table terceros.solicitud_titular add constraint fk_solicitud_titular_tercero_id foreign key (predio_id, tercero_id) references terceros.tercero(predio_id, id);
alter table terceros.solicitud_titular drop constraint if exists fk_solicitud_titular_atendida_por;
alter table terceros.solicitud_titular add constraint fk_solicitud_titular_atendida_por foreign key (atendida_por) references nucleo.usuario(id);
create index if not exists ix_solicitud_titular_tercero_id on terceros.solicitud_titular (tercero_id);
create index if not exists ix_solicitud_titular_atendida_por on terceros.solicitud_titular (atendida_por);
drop trigger if exists tg_solicitud_titular_actualizado on terceros.solicitud_titular;
create trigger tg_solicitud_titular_actualizado before update on terceros.solicitud_titular for each row execute function nucleo.marcar_actualizado();
alter table terceros.solicitud_titular enable row level security;
alter table terceros.solicitud_titular force row level security;
drop policy if exists aislamiento_predio on terceros.solicitud_titular;
create policy aislamiento_predio on terceros.solicitud_titular using (predio_id = nucleo.predio_actual()) with check (predio_id = nucleo.predio_actual());
drop trigger if exists tg_solicitud_titular_auditoria on terceros.solicitud_titular;
create trigger tg_solicitud_titular_auditoria after insert or update or delete on terceros.solicitud_titular for each row execute function nucleo.auditar();
comment on table terceros.solicitud_titular is 'Consulta, rectificación o supresión que pide el titular de los datos (Ley 1581, TER-03), con su plazo legal y la respuesta.';
comment on column terceros.solicitud_titular.id is 'Identificador interno (número consecutivo generado por la base de datos)';
comment on column terceros.solicitud_titular.predio_id is 'Finca a la que pertenece el registro; lo pone la base según la sesión y la seguridad por filas impide ver otras fincas';
comment on column terceros.solicitud_titular.tercero_id is 'Titular que hace la solicitud';
comment on column terceros.solicitud_titular.tipo is 'Qué pide: la consulta tiene 10 días hábiles; la rectificación y la supresión (reclamos), 15 (valores: consulta, rectificacion, supresion)';
comment on column terceros.solicitud_titular.detalle is 'Lo que pide el titular, en sus palabras';
comment on column terceros.solicitud_titular.recibida_en is 'Día en que llegó la solicitud';
comment on column terceros.solicitud_titular.vence_en is 'Último día para responder (lo calcula la base)';
comment on column terceros.solicitud_titular.respuesta is 'Lo que se le respondió; en la supresión dice qué se conserva y por qué';
comment on column terceros.solicitud_titular.cerrada_en is 'Cuándo se respondió y cerró; vacío = abierta';
comment on column terceros.solicitud_titular.atendida_por is 'Persona que la cerró';
comment on column terceros.solicitud_titular.creado_en is 'Fecha y hora de creación del registro';
comment on column terceros.solicitud_titular.actualizado_en is 'Fecha y hora de la última modificación';
grant select, insert, update, delete on terceros.solicitud_titular to guayacan_app;
insert into nucleo.permiso (codigo, nombre, modulo) select 'terceros.atender_titular', 'Atender solicitudes del titular de datos y anonimizar', 'terceros'
where not exists (select 1 from nucleo.permiso where codigo = 'terceros.atender_titular');
insert into nucleo.rol_permiso (rol_id, permiso_id)
select r.id, p.id from nucleo.rol r join nucleo.permiso p on p.codigo = 'terceros.atender_titular'
where r.codigo in ('administrador')
  and not exists (select 1 from nucleo.rol_permiso rp where rp.rol_id = r.id and rp.permiso_id = p.id);

-- TER-03: la solicitud del titular tiene plazo legal (Ley 1581 arts. 14 y 15: consulta 10 días hábiles, reclamo 15).
-- No se borra; se cierra una vez, por una persona y con la respuesta escrita.
-- shortcut: los días hábiles no descuentan festivos, cuando haya calendario de festivos restarlos aquí.
create or replace function terceros.proteger_solicitud_titular() returns trigger language plpgsql as $$
begin
  if tg_op = 'DELETE' then raise exception 'Una solicitud del titular no se borra: se responde y se cierra'; end if;
  if tg_op = 'UPDATE' and old.cerrada_en is not null then raise exception 'La solicitud % ya está cerrada', old.id; end if;
  select d into new.vence_en from generate_series(new.recibida_en + 1, new.recibida_en + 30, interval '1 day') d
   where extract(isodow from d) < 6 order by d offset (case new.tipo when 'consulta' then 10 else 15 end) - 1 limit 1;
  if new.cerrada_en is not null then
    perform nucleo.exigir_persona('cerrar una solicitud del titular');
    if nullif(btrim(new.respuesta), '') is null then raise exception 'Para cerrar la solicitud escriba la respuesta al titular'; end if;
    new.atendida_por := nucleo.usuario_actual();
  end if;
  return new;
end $$;
drop trigger if exists tg_solicitud_titular_proteger on terceros.solicitud_titular;
create trigger tg_solicitud_titular_proteger before insert or update or delete on terceros.solicitud_titular for each row execute function terceros.proteger_solicitud_titular();

-- TER-03 paso 2: cuántos registros de cada tabla apuntan al titular (fichas, conversaciones, visitas...), para el informe.
create or replace function terceros.registros_del_titular(p_tercero bigint) returns jsonb language plpgsql stable as $$
declare r record; v_n bigint; v_res jsonb := '{}';
begin
  for r in select c.conrelid::regclass::text tabla, a.attname columna
             from pg_constraint c join pg_attribute a on a.attrelid = c.conrelid and a.attnum = c.conkey[array_length(c.conkey, 1)]
            where c.contype = 'f' and c.confrelid = 'terceros.tercero'::regclass and c.conrelid <> 'terceros.tercero'::regclass loop
    execute format('select count(*) from %s where %I = $1', r.tabla, r.columna) into v_n using p_tercero;
    if v_n > 0 then v_res := v_res || jsonb_build_object(r.tabla || '.' || r.columna, v_n); end if;
  end loop;
  return v_res;
end $$;

-- TER-03 paso 3: suprimir con una solicitud de supresión abierta. Se revocan las autorizaciones vigentes (la biometría
-- apaga el acceso facial) y se borra el contacto. 3a: si hay facturas, nómina o asientos, la ley obliga a conservar
-- nombre y documento; si no, también se borran. Devuelve lo que se le explica al titular.
create or replace function terceros.anonimizar(p_tercero bigint) returns text language plpgsql as $$
declare v_legal boolean;
begin
  perform nucleo.exigir_persona('anonimizar un titular');
  if not exists (select 1 from terceros.solicitud_titular where tercero_id = p_tercero and tipo = 'supresion' and cerrada_en is null) then
    raise exception 'Para anonimizar al tercero % registre primero su solicitud de supresión', p_tercero;
  end if;
  v_legal := exists (select 1 from comercial.factura f join terceros.cliente c on c.id = f.cliente_id where c.tercero_id = p_tercero)
          or exists (select 1 from nomina.liquidacion l join terceros.empleado e on e.id = l.empleado_id where e.tercero_id = p_tercero)
          or exists (select 1 from finanzas.movimiento_contable where tercero_id = p_tercero);
  update terceros.consentimiento_datos set revocado_en = now() where tercero_id = p_tercero and revocado_en is null;
  update terceros.tercero set correo = null, telefono = null, whatsapp = null, direccion = null, codigo_dane_municipio = null
   where id = p_tercero;
  if v_legal then
    return 'Se borraron su contacto y dirección y se revocaron sus autorizaciones. Se conservan su nombre y documento '
        || 'porque aparecen en facturas, nómina o contabilidad, que la ley obliga a guardar por 10 años.';
  end if;
  update terceros.tercero set nombres = case tipo_persona when 'natural' then 'Titular anonimizado' end, apellidos = null,
         razon_social = case tipo_persona when 'juridica' then 'Titular anonimizado' end,
         tipo_documento = null, numero_documento = null, digito_verificacion = null
   where id = p_tercero;
  return 'Se borraron sus datos personales y se revocaron sus autorizaciones; no hay registros que la ley obligue a conservar.';
end $$;

commit;
