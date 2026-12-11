# App `compras` (CMP)

Órdenes de compra, cotizaciones de proveedores y precios de mercado de referencia.

## Casos de uso

| ID | Caso de uso | Fase | Actores | Endpoints de acción |
| --- | --- | --- | --- | --- |
| CMP-01 | Registrar cotizaciones y precios de mercado | 1 | Administrador | CRUD `/api/v1/compras/cotizaciones-proveedor/` y `/precios-mercado/` (escribir exige `compras.registrar_precios`: administrador; leer, todos); la base valida proveedor registrado o nombre, precio positivo, vigencia y rango mín-prom-máx, y exige el enlace de la fuente a lo tomado de la web o cargado por un agente (2a no inventa precios): 422. `GET /comparacion-precios/?producto=`: mejor cotización vigente frente al último precio de mercado y diferencia en %. Migración 037 |
| CMP-02 | Crear y aprobar una orden de compra | 1 | Administrador | CRUD `/api/v1/compras/ordenes-compra/` y `/ordenes-compra/{id}/lineas/` (escribir exige `compras.crear_orden`: administrador y encargado de finca): nace en borrador; consecutivo OC-AAAA-n, fecha (si no llega) y total los pone la base. `POST /ordenes-compra/{id}/aprobar/` y `/anular/ {motivo}` (2a) exigen `compras.aprobar_orden` (administrador, solo personas); aprobar publica `compras.orden_aprobada` para enviarla al proveedor. Sin líneas, aprobada otra vez, cambiar líneas o proveedor fuera de borrador, o tocar una anulada: 422; anular sin motivo: 400. Migración 038 |
| CMP-03 | Recibir una compra en bodega | 1 | Operario de campo | `POST /api/v1/compras/ordenes-compra/{id}/recibir/ {lineas: [{linea, cantidad, bodega, fecha_produccion}, {linea, rechazar: true, observacion}]}` (permiso `compras.recibir_compra`: administrador, encargado y operario; todo o nada): cada recepción crea un lote de compra con el costo pactado (INV-02 hace código, vencimiento, kardex y etiqueta) y la respuesta trae `lotes`; 1a la orden queda parcial hasta que cada línea esté completa o rechazada; 1b rechazo con observación. Publica `compras.compra_recibida` con el valor (FIN-11 aplica el anticipo). Más de lo pedido, orden no aprobada o rechazo sin observación: 422; línea de otra orden o sin bodega: 400. Migración 039 |
| CMP-04 | Emitir un documento soporte electrónico | 1 | Contador | CRUD `/api/v1/compras/documentos-soporte/` {proveedor, orden_compra, descripcion, total} y `POST /documentos-soporte/{id}/transmitir/` (permiso `compras.emitir_documento_soporte`: administrador y contador; solo personas, un agente no lo genera): la base pone el consecutivo DS-n y la fecha; transmitir lo envía al proveedor tecnológico (`guayacan/facturador.py`, simulado mientras no haya contrato): aceptado guarda CUDS y XML y publica `compras.documento_soporte_aceptado` (FIN-02); 2a rechazado guarda el motivo, se corrige y se reenvía. Aceptado ya no cambia ni se reenvía; proveedor distinto al de la orden: 422. Migración 040 |

## Tablas

| Tabla | Modelo | Ruta CRUD | Qué guarda |
| --- | --- | --- | --- |
| `compras.orden_compra` | `OrdenCompra` | `/api/v1/compras/ordenes-compra/` | Compra a un proveedor. |
| `compras.orden_compra_detalle` | `OrdenCompraDetalle` | `/api/v1/compras/ordenes-compra/{id}/lineas/` | Línea de la orden de compra. |
| `compras.cotizacion_proveedor` | `CotizacionProveedor` | `/api/v1/compras/cotizaciones-proveedor/` | Precio ofrecido por un proveedor para un insumo, registrado por una persona o por el agente de mercados. |
| `compras.precio_mercado` | `PrecioMercado` | `/api/v1/compras/precios-mercado/` | Precio de referencia de un producto en un mercado (SIPSA-DANE, Corabastos, Fenavi), usado por el agente analista. |
| `compras.documento_soporte` | `DocumentoSoporte` | `/api/v1/compras/documentos-soporte/` | Documento soporte electrónico de la DIAN para compras a quien no factura (campesinos, permutas). |

## Reglas de la base que protegen esta app

- `compras.aprobar_orden()`
- `compras.estado_recepcion()`
- `compras.preparar_documento_soporte()`
- `compras.preparar_orden()`
- `compras.proteger_linea_orden()`
- `compras.proteger_orden()`
- `compras.rechazar_linea()`
- `compras.recibir_linea()`
- `compras.totalizar_orden()`
- `compras.v_comparacion_precios`
- `compras.validar_precio_referencia()`
- `inventario.entrada_inicial()`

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
