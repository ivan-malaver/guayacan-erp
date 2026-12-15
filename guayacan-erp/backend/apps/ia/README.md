# App `ia` (IA)

Agentes, herramientas, aprobaciones, base de conocimiento, recomendaciones, evaluaciones y consumo de IA.

## Casos de uso

| ID | Caso de uso | Fase | Actores | Endpoints de acción |
| --- | --- | --- | --- | --- |
| IA-01 | Configurar un agente y sus herramientas | 1 | Administrador | CRUD `/api/v1/ia/agentes/` y `/agentes/{id}/herramientas/` (con DELETE para quitar una herramienta): escribir exige `ia.configurar_agentes` (administrador, migración 076) y una persona; pausar = `PATCH {activo: false}`. `/herramientas/` es de solo lectura: el catálogo lo define el servidor MCP. 2a: ligar una herramienta de escritura o que requiere aprobación responde con `advertencia` (la acción final irá a la bandeja, IA-02) |
| IA-02 | Resolver la bandeja de aprobaciones | 1 | Administrador | `GET /api/v1/ia/solicitudes-aprobacion/?estado=pendiente` (la bandeja; sin PATCH) y `POST /solicitudes-aprobacion/{id}/aprobar/ {carga?, comentario?}` y `/rechazar/ {motivo}` (`ia.resolver_bandeja`, administrador, migración 075; solo personas). `ia.resolver_solicitud()`: solo pendiente y sin vencer (422); `ia.proteger_solicitud()`: 3a una persona, rechazar exige motivo, lo resuelto no vuelve atrás. La propuesta de precio la decide VTA-02 (exige `comercial.aprobar_precio`). Lo demás queda aprobado y `ia.solicitud_aprobada` lleva la carga (editada si llegó) al servicio de agentes, que la ejecuta y la marca ejecutada o fallida; `ia.solicitud_rechazada` lleva el motivo. 3b: tarea `solicitudes-vencidas` (cada 15 min) con `ia.vencer_solicitudes()` y evento `ia.solicitud_vencida`. Pendiente: aviso push al llegar una solicitud |
| IA-03 | Alimentar la base de conocimiento | 1 | Administrador | `POST /api/v1/ia/documentos-conocimiento/{id}/indexar/`<br>`POST /api/v1/ia/buscar/` |
| IA-04 | Recibir y seguir recomendaciones de mejora | 1 | Administrador, Familia | CRUD `/api/v1/ia/recomendaciones/` sin PATCH (`?estado=`; el agente las crea) y `POST /recomendaciones/{id}/decidir/ {decision: aceptar \| descartar, motivo}` y `/cerrar/ {resultado}` (`ia.decidir_recomendacion`: administrador y familia, migración 079; solo personas). `ia.decidir_recomendacion()`: solo lo nuevo; aceptar crea la tarea (plazo y prioridad de la recomendación, origen agente); 2a descartar exige motivo, que llega al agente con `ia.recomendacion_descartada`. `ia.cerrar_recomendacion()` exige el resultado. Pendiente: pasar a en_ejecucion cuando la tarea empieza |
| IA-05 | Evaluar las respuestas de los agentes | 1 | Cliente, Administrador | CRUD `/api/v1/ia/evaluaciones-respuesta/` sin PATCH (`?agente=&origen=&desde=&hasta=` para la revisión semanal). Calificación de 1 a 5 (fuera de rango, 422) con motivo y comentario, ligada a `mensaje_ref` (MongoDB). El origen lo pone el servidor: sesión de agente → evaluacion_automatica; con `ia.evaluar_respuestas` (administrador, migración 078) → administrador; los demás → cliente. Paso 3: la corrección del administrador publica `ia.respuesta_corregida`. Pendiente: que el canal pida la calificación al cerrar la atención |
| IA-06 | Controlar el consumo y el costo de la IA | 1 | Administrador | `GET /api/v1/ia/consumos/?desde=&hasta=&agente=` (solo lectura). El orquestador registra cada llamada con `ia.registrar_consumo()` (una fila por agente, día y modelo) y antes de llamar consulta `ia.dentro_del_limite()` (migración 077). Pendiente: que el servicio de agentes llame ambas funciones y 2a (mensaje fijo y paso a una persona al llegar al límite) |
| IA-07 | Pronosticar la demanda | 3 · `pronostico_demanda` | Tareas programadas | CRUD |
| IA-08 | Diagnosticar una foto de campo | 2 · `diagnostico_imagen` | Operario de campo | CRUD |
| IA-09 | Simular un escenario y registrar la decisión | 2 | Familia | CRUD |

## Tablas

| Tabla | Modelo | Ruta CRUD | Qué guarda |
| --- | --- | --- | --- |
| `ia.agente` | `Agente` | `/api/v1/ia/agentes/` | Agente de IA con un rol, sus instrucciones versionadas, su modelo y su nivel de autonomía. |
| `ia.herramienta` | `Herramienta` | `/api/v1/ia/herramientas/` | Función del ERP que un agente puede invocar (por MCP o API), con su nivel de riesgo. |
| `ia.agente_herramienta` | `AgenteHerramienta` | `/api/v1/ia/agentes/{id}/herramientas/` | Qué herramientas puede usar cada agente (mínimo privilegio). |
| `ia.solicitud_aprobacion` | `SolicitudAprobacion` | `/api/v1/ia/solicitudes-aprobacion/` | Bandeja del administrador: toda acción que un agente quiere hacer y requiere permiso humano. |
| `ia.documento_conocimiento` | `DocumentoConocimiento` | `/api/v1/ia/documentos-conocimiento/` | Fuente de la base de conocimiento: fichas de producto, políticas, preguntas frecuentes, manuales técnicos, informes. |
| `ia.fragmento_conocimiento` | `FragmentoConocimiento` | `/api/v1/ia/fragmentos-conocimiento/` | Trozo de un documento con su vector semántico (pgvector) para que los agentes encuentren la información relevante (RAG). |
| `ia.recomendacion` | `Recomendacion` | `/api/v1/ia/recomendaciones/` | Plan de acción o mejora continua propuesto por un agente analista, con su seguimiento (ciclo PHVA). |
| `ia.evaluacion_respuesta` | `EvaluacionRespuesta` | `/api/v1/ia/evaluaciones-respuesta/` | Calificación de una respuesta de un agente por el cliente o el administrador; alimenta la mejora de instrucciones y conocimiento. |
| `ia.consumo_ia` | `ConsumoIa` | `/api/v1/ia/consumos/` | Tokens y costo por agente, modelo y día, para controlar el gasto. |
| `ia.regla_conversacion` | `ReglaConversacion` | `/api/v1/ia/reglas-conversacion/` | Guardia del orquestador: temas permitidos, temas que se rechazan con cortesía y casos que pasan a una persona. |
| `ia.escalamiento` | `Escalamiento` | `/api/v1/ia/escalamientos/` | Conversación pasada a una persona: motivo, quién la atiende y hasta cuándo se puede responder según la ventana del canal. |
| `ia.modelo_pronostico` | `ModeloPronostico` | `/api/v1/ia/modelos-pronostico/` | Modelo de pronóstico de demanda entrenado; gana el de menor error (necesita al menos 12 meses de ventas). |
| `ia.pronostico_demanda` | `PronosticoDemanda` | `/api/v1/ia/pronosticos-demanda/` | Cantidad esperada de venta por producto y periodo, con su rango. |
| `ia.diagnostico_imagen` | `DiagnosticoImagen` | `/api/v1/ia/diagnosticos-imagen/` | Foto de hoja, fruto o animal analizada por el agente Agrónomo. Es una propuesta: no crea compras ni aplicaciones; la confirma una persona. |
| `ia.escenario` | `Escenario` | `/api/v1/ia/escenarios/` | Simulación "qué pasa si" (sube el concentrado 10 %, se pasa de 100 a 500 gallinas, cae la postura). |
| `ia.decision` | `Decision` | `/api/v1/ia/decisiones/` | Registro de decisiones: contexto, opciones, evidencia, quién decidió y, después, el resultado. Memoria de la finca. |

## Reglas de la base que protegen esta app

- `ciclo PHVA semanal`
- `ia.cerrar_recomendacion()`
- `ia.decidir_recomendacion()`
- `ia.dentro_del_limite()`
- `ia.proteger_solicitud()`
- `ia.registrar_consumo()`
- `ia.resolver_solicitud()`
- `ia.validar_decision()`
- `ia.validar_diagnostico()`
- `ia.vencer_solicitudes()`
- `límite de costo diario por agente`
- `mínimo 12 meses de ventas`
- `mínimo privilegio`
- `nucleo.exigir_persona()`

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
