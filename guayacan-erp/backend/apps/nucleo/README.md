# App `nucleo` (NUC)

Usuarios, roles, permisos, parámetros con vigencia, auditoría, predio y zonas, eventos de integración.

## Casos de uso

| ID | Caso de uso | Fase | Actores | Endpoints de acción |
| --- | --- | --- | --- | --- |
| NUC-01 | Configurar la finca, sus zonas y el mapa | 1 | Administrador | CRUD `/api/v1/nucleo/predios/` (solo GET y PATCH de la finca de la sesión) y `/zonas/`; escribir exige `nucleo.configurar_finca` (administrador, migración 074). La geometría va en EWKT CTM12 (`SRID=9377;POLYGON((...))`) y `nucleo.validar_zona()` rechaza polígonos inválidos (422). `GET /zonas/?formato=geojson`: FeatureCollection en WGS84 para el mapa; 2a: la zona sin polígono trae `sin_geometria`. 4a código repetido 409; 4b otra finca, RLS; 5a: se desactiva con `activa`. La migración siembra EPSG 9377 en `spatial_ref_sys` si falta. Pendiente: importar KML (el frontend convierte) |
| NUC-02 | Gestionar usuarios, roles y permisos | 1 | Administrador | CRUD `/api/v1/nucleo/usuarios/`, `/usuarios/{id}/roles/`, `/roles/`, `/permisos/` y `/roles/{id}/permisos/`. Escribir exige `nucleo.gestionar_usuarios` (solo administrador, migración 069); antes cualquier usuario con sesión podía darse un rol. Cada finca ve solo a los usuarios con un rol en ella; `es_superusuario` es de solo lectura. El usuario nace sin contraseña usable. 1a: el correo repetido devuelve el mismo usuario (200) y se le asigna el rol en esta finca. 3a y 3b: `seguridad.vigilar_privilegios()` alerta. Pendiente: enviar el enlace para fijar la contraseña (SEG-02) y revocar sesiones al desactivar (SEG-05); roles y permisos son catálogo compartido entre fincas |
| NUC-03 | Administrar parámetros con vigencia | 1 | Administrador, Contador | CRUD `/api/v1/nucleo/parametros/` sin PATCH (`?clave=` trae el historial). Leer: los nacionales y los de la finca; registrar exige `nucleo.gestionar_parametros` (administrador y contador, migración 070) y siempre guarda el valor de esta finca (3a: el nacional sigue para las demás). `nucleo.cerrar_vigencia_parametro()` cierra la vigencia anterior el día previo. 3b: la respuesta trae `advertencia` si hay periodos de nómina o contabilidad cerrados desde esa fecha |
| NUC-04 | Encender o apagar una función de la finca | 1 | Administrador | `GET /api/v1/nucleo/funcionalidades/` (por fase) y `PATCH /funcionalidades/{codigo}/ {activa}`: solo cambia `activa`; exige `nucleo.gestionar_funciones` (administrador, migración 071) y nunca un agente. `nucleo.registrar_activacion()` guarda quién y cuándo. 2a: apagar conserva los datos; 3a: `nucleo.exigir_funcion()` responde «La función X no está activa en esta finca» (422) |
| NUC-05 | Sincronizar registros capturados sin conexión | 1 | Operario de campo, Vendedor | `POST /api/v1/sincronizacion/lote/` (`guayacan/sincronizacion.py`, pruebas en `guayacan/tests/test_sincronizacion.py`): hasta 200 registros de las tablas de `guayacan/captura.py`, en orden de captura, cada uno en su punto de guardado (3a); `ON CONFLICT (id_cliente) DO NOTHING` (3b); responde creado, repetido, actualizado, obsoleto o rechazado. Crear exige el mismo permiso que la vista de la tabla y una persona (antes la sincronización se saltaba esos permisos). Cambios sin conexión solo en lo del trabajador (`ACTUALIZABLES`) |
| NUC-06 | Consultar la auditoría de cambios | 1 | Administrador, Contador, Auditor externo | `GET /api/v1/nucleo/auditoria/?tabla=&registro=&usuario=&desde=&hasta=` (lo más reciente primero; fecha mala 400). Solo lectura (antes la API aceptaba POST) y exige `nucleo.ver_auditoria` (administrador y contador, migración 072). La llena `nucleo.auditar()`; la base no deja cambiarla ni borrarla. 3a: las exportaciones quedan en la auditoría y la exportación masiva alerta (SEG-03). Pendiente: rol de auditor externo de solo lectura |
| NUC-07 | Registrar una nota de voz en campo y confirmarla | 2 · `notas_voz` | Operario de campo | `POST /api/v1/nucleo/notas-voz/` (o en el lote de NUC-05) exige `nucleo.registrar_nota_voz` (operario de granja, encargado y administrador, migración 083); la base pone quién grabó. `PATCH /notas-voz/{id}/ {transcripcion, interpretacion}` exige `nucleo.interpretar_nota_voz` (administrador: el usuario del servicio de agentes); la propuesta va como `{"tabla": "produccion.registro_postura", "valores": {...}}` y la nota pasa a interpretada. `POST /notas-voz/{id}/confirmar/ {valores?}` (paso 4: valores corregidos) crea el registro como NUC-05 (tabla de captura, permiso de su vista, su serializer y el `id_cliente` de la nota) y `POST /notas-voz/{id}/descartar/` (4a); solo personas. `nucleo.preparar_nota_voz()`: solo se confirma una nota interpretada y solo quien la grabó, 3a sin propuesta 422, lo resuelto no cambia (422) y de la nota solo cambian transcripción, interpretación y estado. 5a: si la tabla destino rechaza el registro, nada se guarda y la nota sigue interpretada. Pendiente: subir el audio a MinIO y transcribir (servicio de agentes, IA-03) |
| NUC-08 | Practicar en la finca de aprendizaje | 1 · `modo_aprendiz` | Estudiante, Instructor | `GET /api/v1/nucleo/mis-fincas/` trae `es_practica` (la app pinta la franja de aviso) y se cambia de finca con la cabecera `X-Predio`. `nucleo.predios_del_usuario()` (migración 084) oculta la finca de práctica si su `modo_aprendiz` está apagado: no sale en el selector y el middleware niega la entrada (403 `finca_no_permitida`); 1a: sin rol en ella tampoco. La finca de práctica tiene sus propias funciones (copia de la real, con `modo_aprendiz` encendido) y la RLS la separa por completo. Paso 4: el instructor consulta la auditoría (`nucleo.ver_auditoria`). Pendiente: 3a reiniciar la finca de práctica con datos de ejemplo (falta definir el juego de datos) |
| NUC-09 | Publicar los eventos de integración | 1 | Tareas programadas | Sin endpoint: tarea `publicar-eventos` (cada 10 s, `guayacan.tareas.publicar_eventos`) entrega los pendientes de `nucleo.evento_salida` a Redis Streams (`guayacan.eventos`) con `FOR UPDATE SKIP LOCKED` y los marca publicados. 2a: si Redis no responde suman un intento y siguen pendientes; al quinto pasan a fallido con una alerta (`seguridad.alerta_seguridad`, tipo otro, alta). 4a: los consumidores son idempotentes por el id del evento. El outbox se lee en `/nucleo/eventos-salida/` (`nucleo.gestionar_integraciones`) |
| NUC-10 | Administrar llaves de API B2B y webhooks | 3 · `api_b2b` | Administrador | `POST /api/v1/nucleo/llaves-api/ {tercero, nombre, alcances, limite_por_minuto, vence_en, activa}` (`nucleo.gestionar_integraciones`, solo personas) entrega la llave `gyc_xxxxxxxx.<secreto>` una sola vez; la base guarda el prefijo y la huella SHA-256. `nucleo.validar_llave_api()`: 1a solo un cliente, alcances `catalogo:leer`, `pedidos:leer`, `pedidos:crear`. 3a se revoca con `PATCH {activa: false}`. El sistema del cliente llama con `Authorization: Llave ...`: `GET /api/b2b/v1/catalogo/` (precios de su lista o PUBLICO) y `POST /api/b2b/v1/pedidos/ {lineas: [{sku, cantidad}]}` (entra en borrador por VTA-03 para el vendedor); sin el alcance 403. `nucleo.autenticar_llave_api()` (migración 085, security definer) fija la finca de la llave; llave falsa, vencida, revocada, IP bloqueada o `api_b2b` apagada: 401; 3b la llave señuelo bloquea la IP y alerta (se guarda aunque responda 401). 4b: la tarea `entregar-webhooks` (cada 30 s) firma cada evento suscrito con HMAC-SHA256 (cabecera `X-Guayacan-Firma`, secreto en la variable del `.env` que nombra `secreto_ref`), reintenta a 1, 2, 4... minutos y tras 8 intentos la entrega queda fallida y suma a `fallos_seguidos` (con 10 `nucleo.validar_webhook()` apaga la suscripción). Pendiente: el límite por minuto lo aplica Nginx (no está configurado en el repositorio) |

## Tablas

| Tabla | Modelo | Ruta CRUD | Qué guarda |
| --- | --- | --- | --- |
| `nucleo.usuario` | `Usuario` | `/api/v1/nucleo/usuarios/` | Persona que entra al sistema (administrador, operario, contador, cliente con cuenta). Reemplaza el usuario de Django (AUTH_USER_MODEL). |
| `nucleo.rol` | `Rol` | `/api/v1/nucleo/roles/` | Conjunto de permisos que se asigna a usuarios o agentes (administrador, operario de granja, contador, vendedor). |
| `nucleo.permiso` | `Permiso` | `/api/v1/nucleo/permisos/` | Acción concreta que se puede autorizar, por módulo (ej. comercial.aprobar_precio). |
| `nucleo.rol_permiso` | `RolPermiso` | `/api/v1/nucleo/roles/{id}/permisos/` | Qué permisos tiene cada rol (relación muchos a muchos). |
| `nucleo.usuario_rol` | `UsuarioRol` | `/api/v1/nucleo/usuarios/{id}/roles/` | Qué roles tiene cada usuario en cada finca (un usuario puede trabajar en varias fincas con roles distintos). |
| `nucleo.parametro` | `Parametro` | `/api/v1/nucleo/parametros/` | Valores de negocio que cambian con el tiempo (IVA, salario mínimo, tarifa de domicilio, margen mínimo). Nunca van fijos en el código. |
| `nucleo.auditoria` | `Auditoria` | `/api/v1/nucleo/auditoria/` | Registro inalterable de cada cambio importante: quién (persona o agente), qué, cuándo y cómo estaba antes. Particionada por mes. |
| `nucleo.evento_salida` | `EventoSalida` | `/api/v1/nucleo/eventos-salida/` | Bandeja de salida (patrón outbox): cada hecho de negocio se escribe aquí en la misma transacción y luego se publica a MongoDB, a los agentes y a otros servicios. |
| `nucleo.predio` | `Predio` | `/api/v1/nucleo/predios/` | Finca o terreno donde opera el sistema (permite replicarlo en otras fincas). |
| `nucleo.zona` | `Zona` | `/api/v1/nucleo/zonas/` | Área dentro del predio con un uso (galpón, aprisco, estanque, lote de cultivo, potrero, bodega, ronda hídrica). |
| `nucleo.dispositivo_captura` | `DispositivoCaptura` | `/api/v1/nucleo/dispositivos-captura/` | Equipo con el que se capturan datos: celulares con la app, lectores de código de barras, básculas e impresoras de etiquetas. |
| `nucleo.sincronizacion` | `Sincronizacion` | `/api/v1/nucleo/sincronizaciones/` | Cada sincronización de la app sin conexión: cuántos registros subió, cuántos se rechazaron y por qué. |
| `nucleo.funcionalidad` | `Funcionalidad` | `/api/v1/nucleo/funcionalidades/` | Interruptor de funciones por finca (feature flag): lo que aún no tiene equipo o decisión queda construido y apagado, y se enciende sin desplegar otra versión. |
| `nucleo.nota_voz` | `NotaVoz` | `/api/v1/nucleo/notas-voz/` | Nota de voz grabada en campo sin conexión; se transcribe al sincronizar y el operario confirma lo interpretado antes de crear el registro. |
| `nucleo.llave_api` | `LlaveApi` | `/api/v1/nucleo/llaves-api/` | Llave de un cliente B2B (HORECA) para la API: guarda solo su huella, con alcances, límite de peticiones y vencimiento. Se enciende con api_b2b. |
| `nucleo.webhook_suscripcion` | `WebhookSuscripcion` | `/api/v1/nucleo/webhooks-suscripcion/` | Sistema externo (comprador, logística) que recibe eventos firmados del outbox: pedido confirmado, lote despachado, factura emitida. |
| `nucleo.webhook_entrega` | `WebhookEntrega` | `/api/v1/nucleo/webhooks-entrega/` | Intento de entrega de un evento a un webhook, con reintentos. |

## Reglas de la base que protegen esta app

- `ON CONFLICT (predio_id, id_cliente) DO NOTHING`
- `nucleo.auditar()`
- `nucleo.autenticar_llave_api()`
- `nucleo.cerrar_vigencia_parametro()`
- `nucleo.exigir_funcion()`
- `nucleo.funcion_activa()`
- `nucleo.parametro_texto()`
- `nucleo.parametro_valor()`
- `nucleo.predio_actual()`
- `nucleo.predios_del_usuario()`
- `nucleo.registrar_activacion()`
- `nucleo.tiene_permiso()`
- `nucleo.validar_llave_api()`
- `nucleo.validar_webhook()`
- `nucleo.validar_zona()`
- `patrón outbox`
- `seguridad.vigilar_privilegios()`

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
