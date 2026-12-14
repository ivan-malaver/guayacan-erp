# App `personal` (PER)

Tareas, plan de labores, cuadrillas, turnos, ausencias (sin diagnósticos), matriz de responsabilidades, equipos asignados, carné QR o NFC y jornada.

## Casos de uso

| ID | Caso de uso | Fase | Actores | Endpoints de acción |
| --- | --- | --- | --- | --- |
| PER-01 | Configurar áreas de responsabilidad y matriz RACI | 1 | Administrador | CRUD `/api/v1/personal/areas-responsabilidad/`, `/miembros-area/` y `/matrices-responsabilidad/` (leer es abierto; escribir exige `personal.configurar_areas`: solo administrador). La base guarda la historia: un miembro nuevo cierra el día anterior la membresía vigente de la misma persona y, si entra como responsable, al responsable vigente, que sigue como miembro sin serlo (2a); nunca hay dos responsables a la vez. Después solo se cierra la vigencia (`hasta`); cambiar área, persona, responsable o desde, `hasta` antes de `desde` o un miembro que empieza antes del vigente: 422. Nada se borra (el CRUD no tiene DELETE y la base lo rechaza): el área se desactiva con `activa = false`. Migración 054 |
| PER-02 | Definir el plan de labores | 1 | Encargado de finca | CRUD `/api/v1/personal/plantillas-tarea/` (leer es abierto; escribir exige `personal.definir_plan`: encargado de finca y administrador). La base (`personal.validar_plantilla()`) no deja guardar lo que la generación del día o la prenómina no podrían usar (422): la semanal necesita `dias_semana` (1 lunes a 7 domingo), la única su `fecha_unica` (columna nueva: la tarea se crea ese día), jornal o destajo su `valor_unitario`, el destajo su `unidad_destajo`, y `pasos` es una lista de textos. 1a `activa = false` deja de generar tareas. Migración 055 |
| PER-03 | Generar las tareas del día | 1 | Tareas programadas | POST `/api/v1/personal/tareas/generar-dia/` {fecha} (por omisión hoy; un día pasado: 400). Exige `personal.definir_plan` (encargado de finca y administrador, el mismo de PER-02; decisión del usuario). La tarea `tareas-del-dia` (Celery, 4:30) hace lo mismo cada mañana. `personal.generar_tareas_del_dia()` crea las tareas pendientes y sin asignar con sus pasos; generar dos veces el mismo día no duplica. 2a: un agente no asigna (`personal.validar_tarea()`). Responde `{creadas}`. Sin migración. Pendiente: propuestas de asignación del Coordinador (IA) |
| PER-04 | Asignar una tarea | 1 | Encargado de finca | CRUD |
| PER-05 | Ejecutar una tarea con evidencia | 1 | Operario de campo | CRUD |
| PER-06 | Aprobar o devolver una tarea | 1 | Encargado de finca | `POST /api/v1/personal/tareas/{id}/aprobar/` |
| PER-07 | Armar y publicar el cronograma de turnos | 2 | Encargado de finca | POST `/api/v1/personal/cronogramas/{id}/generar/` (`{creados}`), GET `/cronogramas/{id}/huecos/` (fecha, hora, requeridas, programadas) y POST `/cronogramas/{id}/publicar/` `{permitir_huecos}`. Generar y publicar exigen `personal.publicar_cronograma` (encargado de finca y administrador, ya sembrado); publicar, además, una persona; ver los huecos es abierto. El cronograma y sus patrones se arman por el CRUD (`/cronogramas/`, `/asignaciones-patron/`, `/requerimientos-cobertura/`) y los ajustes van por `/turnos/`; el `estado` no se cambia por el CRUD. La base: genera solo en borrador, salta ausencias y lo ya generado (generar otra vez no falla, migración 056); 3a el turno de noche suma al día en que empieza; 4a cruces o menos de 10 h de descanso: 422; 5a más de 42 + 12 h por semana, 7 días sin descanso o huecos: 422 con el detalle; 5b con `permitir_huecos` se publica y los huecos vuelven en la respuesta como advertencia. Publicar otra vez no cambia nada. POST `/cronogramas/{id}/cerrar/` (mismo permiso, una persona) cierra solo uno publicado (422 si no, migración 057) y cerrado ya no cambia. Evento `personal.cronograma_publicado`. Pendiente: propuestas del Coordinador (IA) |
| PER-08 | Registrar disponibilidad y ausencias | 2 | Operario de campo, Encargado de finca | CRUD `/api/v1/personal/disponibilidades/` y `/api/v1/personal/ausencias/`. Disponibilidad: cada trabajador escribe la suya; quien tiene `personal.asignar_tarea`, la de cualquiera (si no, 403). Ausencias: leer es abierto; escribir exige `personal.registrar_ausencia` (encargado de finca y administrador, migración 058; decisión del usuario). Quien la registra la aprueba (`aprobada_por`, solo lectura). Nunca guarda diagnóstico, solo tipo y fechas. 2a: si cae sobre turnos ya programados, los turnos quedan y se publica `personal.ausencia_con_turnos` con la lista para que el encargado reasigne (decisión del usuario); desde ahí la base no deja programar turnos ni asignar tareas esos días |
| PER-09 | Registrar la jornada con el carné | 1 | Operario de campo | La jornada nace solo con el carné en portería o en la tableta del área (AGD-04, `agenda.registro_acceso`): la entrada la abre, la salida la cierra y la base calcula las horas. CRUD `/api/v1/personal/jornadas/` sin POST; corregir (PATCH) exige `personal.aprobar_jornada` (encargado de finca y administrador, migración 059; decisión del usuario). 2a: lo que se escribe directo (no desde portería) es manual y necesita `observacion` (columna nueva), también al corregir entrada o salida; las horas se recalculan. POST `/jornadas/{id}/aprobar/` (mismo permiso, una persona): abierta o ya aprobada, 422; aprobada no se edita. La prenómina (NOM-02) toma las aprobadas |
| PER-10 | Organizar cuadrillas | 1 | Encargado de finca | CRUD `/api/v1/personal/cuadrillas/` y `/api/v1/personal/cuadrillas/{id}/miembros/` (también `/cuadrillas-miembro/`). Leer es abierto; escribir exige `personal.asignar_tarea` (encargado de finca y administrador; decisión del usuario, sin migración). La tarea va a una persona o a una cuadrilla, no a ambas (CHECK, 422). Pendiente: 3a reparto del destajo de la cuadrilla entre sus miembros (anotado en NOM-02) |

## Tablas

| Tabla | Modelo | Ruta CRUD | Qué guarda |
| --- | --- | --- | --- |
| `personal.cuadrilla` | `Cuadrilla` | `/api/v1/personal/cuadrillas/` | Grupo de trabajadores que recibe tareas juntos (ej. cuadrilla de cosecha). |
| `personal.cuadrilla_miembro` | `CuadrillaMiembro` | `/api/v1/personal/cuadrillas-miembro/` | Trabajadores de cada cuadrilla, con fechas. |
| `personal.turno` | `Turno` | `/api/v1/personal/turnos/` | Horario de trabajo programado de una persona en un día. |
| `personal.ausencia` | `Ausencia` | `/api/v1/personal/ausencias/` | Vacaciones, permisos, incapacidades y licencias. Guarda solo el tipo y las fechas, nunca el diagnóstico médico. |
| `personal.plantilla_tarea` | `PlantillaTarea` | `/api/v1/personal/plantillas-tarea/` | Labor que se repite (recoger huevos dos veces al día, revisar bebederos, deshierbe semanal) y genera las tareas del día. |
| `personal.tarea` | `Tarea` | `/api/v1/personal/tareas/` | Trabajo concreto con responsable, lugar, plazo y evidencia. Solo se asigna a quien está disponible y habilitado; aprobada no se edita. |
| `personal.paso_tarea` | `PasoTarea` | `/api/v1/personal/tareas/{id}/pasos/` | Paso de la lista de chequeo de una tarea. |
| `personal.evidencia_tarea` | `EvidenciaTarea` | `/api/v1/personal/tareas/{id}/evidencias/` | Prueba de una tarea: foto, lectura del carné o del lote, nota de voz o el registro que creó. |
| `personal.matriz_responsabilidad` | `MatrizResponsabilidad` | `/api/v1/personal/matrices-responsabilidad/` | Matriz RACI: para cada proceso, qué rol lo hace, lo aprueba, es consultado o informado. |
| `personal.asignacion_equipo` | `AsignacionEquipo` | `/api/v1/personal/asignaciones-equipo/` | Quién tiene cada herramienta o equipo, desde cuándo y en qué estado lo recibió y lo devolvió. |
| `personal.credencial_trabajo` | `CredencialTrabajo` | `/api/v1/personal/credenciales-trabajo/` | Carné del trabajador con QR o etiqueta NFC para registrar quién hizo qué, sin biometría. |
| `personal.jornada` | `Jornada` | `/api/v1/personal/jornadas/` | Registro de jornada (entrada, salida, horas y labor) para jornaleros sin tarea asignada ese día. |
| `personal.area_responsabilidad` | `AreaResponsabilidad` | `/api/v1/personal/areas-responsabilidad/` | Área de responsabilidad (galpón, cultivos, turismo y cabañas, bodega y despachos, mantenimiento, vigilancia): agrupa zonas, personas y tareas, con un responsable. |
| `personal.miembro_area` | `MiembroArea` | `/api/v1/personal/miembros-area/` | Personas de cada área, con quién es el responsable (puede aprobar las tareas del área). |
| `personal.patron_turno` | `PatronTurno` | `/api/v1/personal/patrones-turno/` | Patrón de turnos reutilizable: semanal (se eligen días y horas), cíclico (ej. 2 días, 2 noches, 2 de descanso para 24/7) o flexible (se arma a mano). |
| `personal.patron_turno_detalle` | `PatronTurnoDetalle` | `/api/v1/personal/patrones-turno/{id}/dias/` | Día del patrón con su horario (puede cruzar la medianoche) o descanso. |
| `personal.cronograma` | `Cronograma` | `/api/v1/personal/cronogramas/` | Cronograma de trabajo de un área por un periodo: se genera desde patrones, se ajusta a mano y se publica cuando cumple jornada máxima, descanso semanal y cobertura. |
| `personal.asignacion_patron` | `AsignacionPatron` | `/api/v1/personal/asignaciones-patron/` | Qué patrón sigue cada persona dentro del cronograma (con desfase para rotar entre varias personas). |
| `personal.requerimiento_cobertura` | `RequerimientoCobertura` | `/api/v1/personal/requerimientos-cobertura/` | Cuántas personas necesita un área por franja horaria y día (ej. galpón: 1 persona las 24 horas; cabañas: 2 de 8 a 18 los fines de semana). |
| `personal.disponibilidad` | `Disponibilidad` | `/api/v1/personal/disponibilidades/` | Días y horas en que cada persona puede o prefiere trabajar (para armar el cronograma flexible). |

## Reglas de la base que protegen esta app

- `formacion.esta_habilitado()`
- `personal.calcular_jornada()`
- `personal.empleado_disponible()`
- `personal.es_responsable_area()`
- `personal.generar_tareas_del_dia()`
- `personal.generar_turnos()`
- `personal.huecos_cobertura()`
- `personal.proteger_area()`
- `personal.publicar_cronograma()`
- `personal.validar_area_tarea()`
- `personal.validar_miembro_area()`
- `personal.validar_plantilla()`
- `personal.validar_tarea()`
- `personal.validar_turno()`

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
