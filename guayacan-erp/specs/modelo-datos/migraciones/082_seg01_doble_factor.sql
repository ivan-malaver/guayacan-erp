-- GuayacanERP · Migración 082 · SEG-01 y SEG-02: doble factor TOTP
-- secreto_ref pasa a varchar(200): guarda el secreto TOTP cifrado con Fernet (clave GUAYACAN_CLAVE_SECRETOS) o la
-- huella Argon2 de un código de respaldo.
-- Para bases cargadas con datos_iniciales.sql anteriores. Una base nueva no la necesita.
-- Se puede correr más de una vez.  psql -d guayacan -v ON_ERROR_STOP=1 -f specs/modelo-datos/migraciones/082_seg01_doble_factor.sql
\set ON_ERROR_STOP 1
begin;

alter table seguridad.factor_autenticacion alter column secreto_ref type varchar(200);


commit;
