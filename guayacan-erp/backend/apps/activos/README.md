# App `activos` (ACT)

Hoja de vida de equipos, planes y órdenes de mantenimiento, uso, repuestos y depreciación.

## Casos de uso

| ID | Caso de uso | Fase | Actores | Endpoints de acción |
| --- | --- | --- | --- | --- |
| ACT-01 | Registrar un activo con su hoja de vida | 2 | Administrador | CRUD `/api/v1/activos/activos/` y `/planes-mantenimiento/` (escribir exige `activos.gestionar_activos`: administrador; leer, todos). La base exige fecha de compra y vida útil al activo que se deprecia y un residual entre cero y el valor de compra (422); código repetido: 409; 1a dado de baja deja de depreciarse y no vuelve a operar (422). Migración 041 |
| ACT-02 | Registrar el uso de un activo | 2 | Operario de campo | CRUD `/api/v1/activos/usos-activo/ {activo, fecha, horas, km, combustible_litros}` (escribir exige `activos.registrar_uso`: administrador, encargado y operario; 2a la pasarela entra por la sincronización): `activos.sumar_uso()` suma al horómetro u odómetro. Sin horas ni km o sobre un activo dañado o dado de baja: 422; un uso no se edita (422). Migración 042 |
| ACT-03 | Generar y cerrar órdenes de mantenimiento | 2 | Tareas programadas, Encargado de finca, Operario de campo | `POST /api/v1/activos/ordenes-trabajo/generar/ {fecha}` crea las órdenes de los planes vencidos con su tarea (lo mismo que la tarea diaria `ordenes-mantenimiento`; 1a no duplica la abierta); `POST /ordenes-trabajo/` abre una correctiva a mano, que también llega como tarea; `POST /ordenes-trabajo/{id}/cerrar/ {lectura_cierre, costo_mano_obra}` cierra, reinicia el plan y publica `activos.orden_cerrada` (todo con `activos.gestionar_mantenimiento`: administrador y encargado). `POST /ordenes-trabajo/{id}/repuestos/ {producto, cantidad}` (`activos.registrar_uso`): 3a sale del kardex del lote que vence primero y suma su costo. Sin existencias, orden cerrada o cerrar otra vez: 422. Migración 043 |
| ACT-04 | Depreciar los activos del mes | 2 | Tareas programadas, Contador | `POST /api/v1/activos/depreciar/?mes=AAAA-MM-DD` (permiso `activos.depreciar`: administrador y contador; solo personas): deprecia el mes en línea recta hasta el residual (1a el mismo mes no se repite) y deja el comprobante DEP-AAAAMM en borrador, 5160 por centro de costo contra 1592, para contabilizarlo con FIN-02; publica `activos.depreciacion_registrada`. Responde {mes, total, comprobante}. La tarea del día 1 hace lo mismo. Sin mes o mes inválido: 400. Migración 044 |
| ACT-05 | Asignar un equipo a un trabajador | 2 | Encargado de finca | CRUD `/api/v1/personal/asignaciones-equipo/ {activo, empleado, estado_entrega}` (escribir exige `personal.asignar_equipo`: administrador y encargado; la hora de entrega la pone la base). Devolver: `PATCH {estado_devolucion}` (la hora, si no llega, la pone la base). Un activo tiene una sola asignación abierta (409); se entrega operativo a un trabajador activo (422); la devolución no se registra dos veces (422); 3a devuelto en mal estado: el activo queda dañado con su orden correctiva (ACT-03). Pendiente: firma del trabajador en la app (paso 2). Migración 045 |

## Tablas

| Tabla | Modelo | Ruta CRUD | Qué guarda |
| --- | --- | --- | --- |
| `activos.activo` | `Activo` | `/api/v1/activos/activos/` | Hoja de vida de cada equipo de la finca (camioneta, motocultor, guadañas, bombas, paneles, dron, robot). |
| `activos.plan_mantenimiento` | `PlanMantenimiento` | `/api/v1/activos/planes-mantenimiento/` | Mantenimiento por horas de uso, kilómetros o días (cambio de aceite, afilado, revisión de la bomba). |
| `activos.orden_trabajo` | `OrdenTrabajo` | `/api/v1/activos/ordenes-trabajo/` | Orden de mantenimiento: la crea sola la regla al vencer el plan y se asigna como tarea; descuenta repuestos del inventario. |
| `activos.repuesto_orden` | `RepuestoOrden` | `/api/v1/activos/ordenes-trabajo/{id}/repuestos/` | Repuesto usado en una orden de trabajo (sale del kardex). |
| `activos.uso_activo` | `UsoActivo` | `/api/v1/activos/usos-activo/` | Uso de un equipo: horas, kilómetros y combustible, cargados al centro de costo que lo usó. |
| `activos.depreciacion` | `Depreciacion` | `/api/v1/activos/depreciaciones/` | Depreciación mensual de cada activo (alimenta la contabilidad y el costo por línea). |

## Reglas de la base que protegen esta app

- `activos.cerrar_orden()`
- `activos.depreciar_mes()`
- `activos.depreciar_y_registrar()`
- `activos.generar_ordenes_trabajo()`
- `activos.preparar_orden_trabajo()`
- `activos.salida_repuesto()`
- `activos.sumar_uso()`
- `activos.validar_activo()`
- `activos.validar_uso()`
- `personal.proteger_asignacion_equipo()`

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
