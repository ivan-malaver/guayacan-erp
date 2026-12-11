# App `inventario` (INV)

Catálogo de productos, bodegas, lotes de inventario y kardex de movimientos.

## Casos de uso

| ID | Caso de uso | Fase | Actores | Endpoints de acción |
| --- | --- | --- | --- | --- |
| INV-01 | Gestionar productos, unidades y bodegas | 1 | Administrador | CRUD `/api/v1/inventario/productos/` y `/bodegas/` (escribir exige `inventario.gestionar_catalogo`: administrador y encargado de finca); `/unidades-medida/` y `/categorias-producto/` son de todas las fincas (escribir exige `inventario.gestionar_catalogo_compartido`: administrador); migración 031. 1a SKU repetido: 409; perecedero sin vida útil al ambiente o bodega con mínima ≥ máxima: 400; 3a refrigerada sin sensor se permite |
| INV-02 | Recibir un lote en bodega y etiquetarlo | 1 | Operario de campo | `POST /api/v1/inventario/lotes-inventario/` y `PATCH /etiquetas/{id}/ {impresa_en}` (escribir exige `inventario.recibir_lote`: administrador, encargado de finca y operario de granja); migración 032. La base estima vencimiento y límite de venta, crea la entrada del kardex, la huella y la etiqueta QR pendiente de imprimir (4a), que vuelve en `etiqueta`; sin `codigo_lote` lo arma (SKU-AAAAMMDD-n); 2a la condición sale de la bodega (refrigerada: vida útil refrigerada). Código ya usado en la finca, aun de otro producto: 409; vencimiento manual sin fecha: 422 |
| INV-03 | Escanear un código y pesar con báscula | 1 | Operario de campo, Vendedor | `POST /api/v1/inventario/lecturas-codigo/ {codigo_leido, accion}`: la base busca la etiqueta y decide el resultado (ok; 2a desconocido; anulado; vencido; rechazado si se saca o despacha un lote que no se puede vender) y la respuesta trae el `lote`. `POST /pesajes/ {peso_bruto_kg, tara_kg, estable, origen}`: el neto lo calcula el servidor; 3a digitado queda marcado por su origen; 3b un movimiento de reserva o venta con un pesaje no estable: 422. Lecturas y pesajes no se editan (422). Sin permiso propio: todo usuario de la finca escanea y pesa. Migración 035 |
| INV-04 | Registrar merma, ajuste o traslado | 1 | Operario de campo, Encargado de finca | `POST /api/v1/inventario/movimientos-inventario/ {lote_inventario, tipo, cantidad, causa_merma, observacion}` con tipo merma, consumo_interno (permiso `inventario.registrar_movimiento`: administrador, encargado y operario), ajuste_entrada o ajuste_salida (además `inventario.ajustar_inventario`: administrador y encargado); otro tipo: 400. `POST /lotes-inventario/{id}/trasladar/ {bodega}` mueve el lote completo (salida y entrada en el kardex; recalcula el vencimiento si cambia la condición). Migración 033. Costo y documento los pone el servicio. 3a merma sin causa, o 'otro' sin observación: 422; 4a más de lo disponible: 422; 4b no se edita (PATCH: 422), se corrige con el movimiento contrario |
| INV-05 | Hacer un conteo físico | 1 | Operario de campo, Encargado de finca | `POST /api/v1/inventario/conteos/ {bodega}` abre el conteo (responsable y fecha los pone el servidor; la base congela lo que dice el sistema de cada lote; uno abierto por bodega, otro: 409). `POST /conteos/{id}/detalles/ {lote_inventario, cantidad_contada}` cuenta (contar otra vez corrige; 2a un lote de otra bodega queda como hallazgo). `POST /conteos/{id}/cerrar/` exige todo contado (si no, 422) y devuelve `diferencias`. Abrir, contar y cerrar exigen `inventario.registrar_movimiento`. `POST /conteos/{id}/ajustar/` (`inventario.ajustar_inventario`, solo personas) crea un ajuste por diferencia (los hallazgos no) y publica `inventario.conteo_ajustado`. Contar en un conteo cerrado o ajustar uno en curso: 422. Migración 036 |
| INV-06 | Vigilar vencimientos y liquidar | 1 | Tareas programadas, Vendedor | `GET /api/v1/inventario/alertas-vencimiento/?semaforo=verde|amarillo|rojo` (todo usuario de la finca; semáforo inválido: 400): perecederos disponibles con días para el límite de venta, semáforo, acción sugerida y, en amarillo, precio de liquidación (`descuento_por_vencer_pct` sobre la lista PUBLICO). La tarea diaria `marcar-vencidos` marca vencido lo pasado de su vencimiento. 2a lo rojo ya no se vende (`puede_venderse`); la merma la registra una persona (INV-04). Sin migración |
| INV-07 | Vigilar la cadena de frío y decidir sobre un lote bloqueado | 2 · `cadena_frio_finca` | Encargado de finca | `POST /api/v1/inventario/bloqueos-lote/{id}/decidir/ {decision, observacion}` (liberado o descartado) y `POST /bloqueos-lote/ {lote_inventario, motivo}` para bloquear a mano; escribir exige `inventario.decidir_bloqueo` (administrador, encargado de finca); migración 034. La base bloquea al pasar la tolerancia (2a antes no), registra quién y cuándo decidió y al descartar crea la merma por calidad. Sin observación: 400 (API) o 422 (base); 3a un agente: 403/422; 3b ya decidido: 422; con el retiro (VTA-12) abierto no se libera: 422, sí se descarta |

## Tablas

| Tabla | Modelo | Ruta CRUD | Qué guarda |
| --- | --- | --- | --- |
| `inventario.unidad_medida` | `UnidadMedida` | `/api/v1/inventario/unidades-medida/` | Unidades (kg, cubeta, unidad, bulto, litro) y su conversión a la unidad base. |
| `inventario.categoria_producto` | `CategoriaProducto` | `/api/v1/inventario/categorias-producto/` | Agrupación jerárquica de productos (huevo, carne en pie, granos, insumos, medicamentos). |
| `inventario.producto` | `Producto` | `/api/v1/inventario/productos/` | Todo lo que se vende, se compra o se produce: cubeta de huevo, kg de tilapia, bulto de concentrado. |
| `inventario.bodega` | `Bodega` | `/api/v1/inventario/bodegas/` | Lugar físico donde se guarda inventario. |
| `inventario.lote_inventario` | `LoteInventario` | `/api/v1/inventario/lotes-inventario/` | Existencia concreta de un producto con fecha, origen y vencimiento. Sus cantidades solo las cambia el kardex (movimiento_inventario); la salida sigue el orden FEFO: primero lo que vence primero. |
| `inventario.movimiento_inventario` | `MovimientoInventario` | `/api/v1/inventario/movimientos-inventario/` | Kardex: cada entrada, salida, ajuste, traslado o merma, con el documento que lo causó. |
| `inventario.etiqueta` | `Etiqueta` | `/api/v1/inventario/etiquetas/` | Código de barras o QR impreso para un lote. Interno (Code 128 o QR) o GS1-128 si la finca obtiene códigos GS1. |
| `inventario.lectura_codigo` | `LecturaCodigo` | `/api/v1/inventario/lecturas-codigo/` | Cada escaneo de un código: qué se leyó, con qué equipo, para qué y qué resultado tuvo. |
| `inventario.pesaje` | `Pesaje` | `/api/v1/inventario/pesajes/` | Lectura de una báscula digital, automática o digitada, con tara y estabilidad. |
| `inventario.conteo_fisico` | `ConteoFisico` | `/api/v1/inventario/conteos/` | Inventario físico de una bodega: se escanea lo que hay y se compara con el sistema. |
| `inventario.conteo_detalle` | `ConteoDetalle` | `/api/v1/inventario/conteos/{id}/detalles/` | Resultado del conteo por lote. |
| `inventario.vehiculo` | `Vehiculo` | `/api/v1/inventario/vehiculos/` | Vehículo de entregas (camioneta, motocarro) y su registrador de temperatura. |
| `inventario.excursion_temperatura` | `ExcursionTemperatura` | `/api/v1/inventario/excursiones-temperatura/` | Periodo en que una nevera o un vehículo estuvo fuera de su rango de temperatura; si supera la tolerancia, bloquea los lotes perecederos. |
| `inventario.bloqueo_lote` | `BloqueoLote` | `/api/v1/inventario/bloqueos-lote/` | Bloqueo de un lote y su decisión: lo pone una regla o una persona; liberarlo o descartarlo siempre lo decide una persona. |

## Reglas de la base que protegen esta app

- `inventario.aplicar_bloqueo()`
- `inventario.ajustar_conteo()`
- `inventario.aplicar_movimiento()`
- `inventario.cerrar_conteo()`
- `inventario.congelar_conteo()`
- `inventario.entrada_inicial()`
- `inventario.estimar_vencimiento()`
- `inventario.etiquetar_lote()`
- `inventario.evaluar_excursion()`
- `inventario.marcar_vencidos()`
- `inventario.preparar_detalle_conteo()`
- `inventario.preparar_lote()`
- `inventario.proteger_conteo()`
- `inventario.proteger_cantidades()`
- `inventario.trasladar_lote()`
- `inventario.v_alertas_vencimiento`
- `inventario.exigir_peso_estable()`
- `inventario.resolver_lectura()`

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
