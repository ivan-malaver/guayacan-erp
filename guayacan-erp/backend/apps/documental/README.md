# App `documental` (DOC)

Documentos con versiones, aprobación, vencimiento y vínculos; los agentes solo leen la versión aprobada y vigente.

## Casos de uso

| ID | Caso de uso | Fase | Actores | Endpoints de acción |
| --- | --- | --- | --- | --- |
| DOC-01 | Publicar un documento con versión aprobada | 1 | Encargado de finca, Administrador | CRUD `/api/v1/documental/documentos/` y `/documentos/{id}/versiones/` (escribir exige `documental.gestionar`: administrador y encargado, migración 066). La versión nace en borrador con `archivo_url` y `hash_sha256`; `POST /documentos/{id}/versiones/{v}/enviar/` y `/aprobar/` (`documental.aprobar`, solo personas). `documental.validar_version()`: borrador → en revisión → aprobada, y la aprueba una persona distinta de quien la envió (`enviada_por`); 3a: una aprobada no cambia su archivo. `documental.obsoletar_anteriores()` (paso 4). Aprobar publica `documental.version_aprobada`. 1a: con datos personales la base exige finalidad y `conservar_hasta`. Pendiente: subir el archivo a MinIO y calcular la huella en el servidor (hoy llegan del cliente) |
| DOC-02 | Vincular documentos y vigilar vencimientos | 1 | Tareas programadas, Encargado de finca | CRUD `/api/v1/documental/vinculos-documento/` (`documental.gestionar`) y `GET /vigentes/?situacion=`: versión aprobada de cada documento con `situacion` y `dias_para_vencer`. Cada noche `documental.avisar_vencimientos()` publica `documental.documento_por_vencer` a 30, 15 y 1 día, una vez por versión y momento (tarea `vencimientos-documentos`). 3a lo resuelve la evaluación del expediente (CUM-03) |
| DOC-03 | Consultar documentos vigentes | 1 | Usuario autenticado | `GET /api/v1/documental/vigentes/?q=&uso_agentes=`: busca en código, título o tipo. 1a: con sesión de agente solo devuelve lo autorizado para agentes y no vencido; `documental.documento_para_agente()` rechaza el resto. Pendiente: enlace de descarga temporal firmado (hoy `archivo_url` es la ruta en MinIO) y copia sin conexión en la PWA |

## Tablas

| Tabla | Modelo | Ruta CRUD | Qué guarda |
| --- | --- | --- | --- |
| `documental.documento` | `Documento` | `/api/v1/documental/documentos/` | Papel que la finca no puede perder: permisos, registros ICA, RUT, contratos, protocolos, manuales, evidencias. Con datos personales sigue la Ley 1581. |
| `documental.version_documento` | `VersionDocumento` | `/api/v1/documental/documentos/{id}/versiones/` | Versión de un documento con su archivo, huella, aprobación y vigencia; solo una aprobada vigente a la vez. |
| `documental.vinculo_documento` | `VinculoDocumento` | `/api/v1/documental/vinculos-documento/` | Une un documento con cualquier registro (un lote, una póliza, un activo, una no conformidad). |

## Reglas de la base que protegen esta app

- `documental.avisar_vencimientos()`
- `documental.documento_para_agente()`
- `documental.obsoletar_anteriores()`
- `documental.v_vigentes`
- `documental.validar_version()`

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
