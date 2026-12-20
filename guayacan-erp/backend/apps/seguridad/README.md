# App `seguridad` (SEG)

Doble factor, sesiones, intentos de acceso, detector de ataques, señuelos, bloqueos, alertas, incidentes, pruebas y copias de seguridad.

## Casos de uso

| ID | Caso de uso | Fase | Actores | Endpoints de acción |
| --- | --- | --- | --- | --- |
| SEG-01 | Iniciar sesión con doble factor | 1 | Usuario autenticado | `POST /api/v1/auth/token/` registra el intento (`seguridad.registrar_intento()`); quien no necesita doble factor recibe los tokens con sesión `contrasena`; quien lo necesita (administrador, contador, superusuario) recibe `{codigo: doble_factor_requerido, desafio, inscrito}` y entra con `POST /auth/doble-factor/verificar/ {desafio, codigo}` (TOTP con un paso de tolerancia, o un código de respaldo que se gasta) → sesión `doble_factor` (`guayacan/doble_factor.py`). La sesión dura 12 h (`seguridad.validar_sesion()`), el token lleva `sid` y cada petición y `POST /auth/token/refrescar/` revisan que siga abierta. 4a: cada código inválido cuenta como intento fallido (`segundo_factor`). En desarrollo (DEBUG) el doble factor se puede omitir: entra sin sesión (shortcut en el código) |
| SEG-02 | Inscribir el segundo factor y recuperar la contraseña | 1 | Usuario autenticado | `POST /api/v1/auth/doble-factor/inscribir/ {desafio}` → `{secreto, uri, inscripcion}` (QR otpauth); luego `{desafio, inscripcion, codigo}` guarda el factor, entrega 10 códigos de respaldo una sola vez y abre la sesión (2a: código errado, 401 y se repite). El secreto TOTP se guarda cifrado con Fernet (`GUAYACAN_CLAVE_SECRETOS` en .env, migración 082 amplía `secreto_ref`); los de respaldo, solo su huella Argon2. Pasos 4 y 5: `POST /api/v1/auth/recuperar/ {correo}` envía al correo el enlace (vale 30 minutos, `PASSWORD_RESET_TIMEOUT`); 4a responde igual si el correo no existe. Sirve también para la primera contraseña de quien creó el administrador (NUC-02). `POST /auth/recuperar/confirmar/ {usuario, token, contrasena}` pasa los validadores de Django, guarda la contraseña y cierra todas las sesiones (`seguridad.revocar_sesiones()`); el enlace sirve una sola vez. 5a: `POST /api/v1/seguridad/factores-autenticacion/revocar/ {usuario}` (`seguridad.revocar_factor`, administrador, solo personas; migración 086) apaga el TOTP y los códigos de respaldo y cierra sus sesiones (`seguridad.revocar_factores()`: solo quien trabaja en la finca; sin factor activo 422). Correo: `EMAIL_*`, `CORREO_REMITENTE` y `URL_FRONTEND` en .env (en desarrollo sale por la consola). Pendiente: llaves de acceso (WebAuthn), que piden una dependencia nueva y la pantalla |
| SEG-03 | Detectar y bloquear ataques de acceso | 1 | Tareas programadas | Sin endpoint propio: corre dentro de `POST /api/v1/auth/token/` (`seguridad.registrar_intento()`, cada intento queda guardado aunque responda 401) y en disparadores de la base. 5 fallos en 15 minutos bloquean la cuenta 30 minutos (`fuerza_bruta_cuenta`); 10 cuentas distintas fallidas desde una IP en 10 minutos bloquean la IP 60 minutos (`relleno_credenciales`); 2a la cuenta o la llave señuelo bloquea la IP 24 horas con alerta crítica; 2b toda exportación deja su fila `exportar` en la auditoría (`nucleo.registrar_exportacion()`, migración 087; hoy la llama NOM-07) y `seguridad.vigilar_exportaciones()` alerta y cierra las sesiones con 20 en una hora; 2c `seguridad.vigilar_privilegios()` alerta al dar administrador o contador, cambiar permisos o volverse superusuario. Las alertas salen en el tablero (SEG-04) y el Vigía las consulta sin poder bloquear (5a) |
| SEG-04 | Atender una alerta o un incidente de seguridad | 1 | Administrador | `GET /api/v1/seguridad/tablero/` (alertas de 24 h, nuevas, bloqueos activos, accesos fallidos, última copia, última corrida por tipo), `PATCH /alertas-seguridad/{id}/ {estado, incidente}` (sin POST: las crea la base) y CRUD `/incidentes/`. Toda la app exige `seguridad.atender_alerta` (administrador). `seguridad.proteger_alerta()`: solo la atención; 3a la severidad no cambia. `seguridad.proteger_incidente()` (migración 080): se cierra una vez, por una persona, con lecciones; 4a con datos personales exige `reportado_sic_en` |
| SEG-05 | Revocar sesiones y levantar bloqueos | 1 | Administrador | `POST /api/v1/seguridad/sesiones/{id}/revocar/ {motivo, todas?}` (una o todas las del usuario) y `POST /bloqueos/{id}/levantar/ {motivo}` (`seguridad.atender_alerta`, solo personas). Migración 081: `seguridad.proteger_sesion()` y `seguridad.proteger_bloqueo()` (una vez, con motivo; no se borran); `seguridad.revocar_al_desactivar()` cierra las sesiones del usuario desactivado. El siguiente uso del token revocado o su refresco responde 401 (`guayacan/sesion.py`, `JWTConSesion`) |
| SEG-06 | Registrar una corrida de pruebas | 1 | Integración continua | `POST /api/v1/seguridad/ejecuciones-prueba/` (solo inserción, sin PATCH; `seguridad.atender_alerta`, el CI usa un usuario técnico con ese permiso). 1a: `seguridad.avisar_prueba_fallida()` alerta si hay fallas (alta si hay hallazgos críticos o es producción). El tablero muestra la última por tipo. Pendiente: enviar la corrida desde el job de CI |
| SEG-07 | Verificar copias de seguridad y restauraciones | 1 | Tareas programadas, Administrador | `GET /api/v1/seguridad/copias-seguridad/` (solo lectura; las registra el script de copias). 1a: la copia sin cifrar la rechaza un CHECK. Tarea diaria `revisar-copias` con `seguridad.revisar_copias()`: alerta sin copia exitosa en 26 h o sin restauración probada en 35 días. Pendiente 4a: registrar la restauración fallida (no hay columna de resultado) y el script de copias |

## Tablas

| Tabla | Modelo | Ruta CRUD | Qué guarda |
| --- | --- | --- | --- |
| `seguridad.factor_autenticacion` | `FactorAutenticacion` | `/api/v1/seguridad/factores-autenticacion/` | Segundo factor del usuario: app TOTP o llave de acceso (passkey/WebAuthn). Obligatorio para administrador y contador. El secreto vive en el gestor de secretos. |
| `seguridad.sesion_usuario` | `SesionUsuario` | `/api/v1/seguridad/sesiones-usuario/` | Sesión iniciada: método, IP, dispositivo y vencimiento; se puede revocar en bloque ante un incidente. |
| `seguridad.intento_acceso` | `IntentoAcceso` | `/api/v1/seguridad/intentos-acceso/` | Cada intento de inicio de sesión, exitoso o no (solo inserción). Alimenta el detector de ataques. |
| `seguridad.regla_deteccion` | `ReglaDeteccion` | `/api/v1/seguridad/reglas-deteccion/` | Regla del detector de ataques: cuántos hechos en cuánto tiempo, severidad y respuesta automática. |
| `seguridad.bloqueo` | `Bloqueo` | `/api/v1/seguridad/bloqueos/` | Bloqueo temporal de una cuenta o una IP por una regla o una persona. |
| `seguridad.senuelo` | `Senuelo` | `/api/v1/seguridad/senuelos/` | Señuelo para intrusos (cuenta, llave de API o URL que nadie legítimo usa): tocarlo dispara una alerta crítica y bloquea la IP. |
| `seguridad.alerta_seguridad` | `AlertaSeguridad` | `/api/v1/seguridad/alertas-seguridad/` | Hecho sospechoso detectado por las reglas, el WAF, la pasarela o la base (fuerza bruta, escalada de permisos, exportación masiva, señuelo). Solo inserción salvo su atención. |
| `seguridad.incidente` | `Incidente` | `/api/v1/seguridad/incidentes/` | Incidente de seguridad con su atención; si compromete datos personales se reporta a la SIC (Ley 1581). |
| `seguridad.ejecucion_prueba` | `EjecucionPrueba` | `/api/v1/seguridad/ejecuciones-prueba/` | Módulo de pruebas: cada corrida de pruebas (unitarias, de reglas de la base, extremo a extremo, carga, dependencias, SAST, DAST, pentest, restauración de copias) con su resultado. |
| `seguridad.copia_seguridad` | `CopiaSeguridad` | `/api/v1/seguridad/copias-seguridad/` | Copia cifrada de la base o los archivos (regla 3-2-1) y su prueba mensual de restauración. |

## Reglas de la base que protegen esta app

- `seguridad.avisar_prueba_fallida()`
- `seguridad.cuenta_bloqueada()`
- `seguridad.ip_bloqueada()`
- `seguridad.proteger_alerta()`
- `seguridad.proteger_bloqueo()`
- `seguridad.proteger_incidente()`
- `seguridad.proteger_sesion()`
- `seguridad.registrar_intento()`
- `seguridad.requiere_doble_factor()`
- `seguridad.revisar_copias()`
- `seguridad.revocar_sesiones()`
- `seguridad.validar_sesion()`
- `seguridad.vigilar_exportaciones()`
- `solo inserción`

## Archivos de esta carpeta

| Archivo | Qué hace |
| --- | --- |
| `apps.py` | Registra la app en Django |
| `models.py` | Una clase por tabla (generado; no editar) |
| `serializers.py` | Convierte filas en JSON y valida el JSON recibido |
| `views.py` | Endpoints CRUD de cada tabla |
| `urls.py` | Rutas: acciones de los casos de uso (501 mientras se construyen) y CRUD |
| `services.py` | Una función por caso de uso, vacía, con los pasos para construirla |
| `tests/test_casos_de_uso.py` | Una prueba por caso de uso, marcada como pendiente |

## Cómo trabajar aquí

1. Lea la especificación del caso de uso en el documento técnico (pestaña de su grupo) o en `docs/casos-de-uso/`.
2. Quite el `skip` de su prueba en `tests/test_casos_de_uso.py` y escriba el flujo principal y los alternos.
3. Implemente la función de `services.py`; no repita en Python las reglas que ya están en la base.
4. Reemplace la ruta `PorConstruir` de `urls.py` por la vista real.
