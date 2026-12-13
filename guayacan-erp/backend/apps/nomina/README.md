# App `nomina` (NOM)

Conceptos, periodos, novedades, liquidación, prestaciones, PILA, nómina electrónica (apagada) y pagos con doble aprobación.

## Casos de uso

| ID | Caso de uso | Fase | Actores | Endpoints de acción |
| --- | --- | --- | --- | --- |
| NOM-01 | Configurar conceptos y tarifas de nómina | 2 | Contador | CRUD `/api/v1/nomina/conceptos-nomina/` (escribir exige `nomina.configurar`: administrador y contador). Los conceptos que usan la prenómina y la liquidación (SALARIO, AUX_TRANSPORTE, JORNAL, DESTAJO, SALUD_EMP, PENSION_EMP) no cambian de código ni se desactivan, y uno con novedades no cambia de tipo ni de base: 422. Las tarifas van en parámetros con vigencia (NUC-03; 2a los periodos cerrados no cambian). Migración 046 |
| NOM-02 | Preparar la prenómina | 2 | Contador, Encargado de finca | CRUD `/api/v1/nomina/periodos-nomina/` (abrir el periodo) y `POST /periodos/{id}/prenomina/` (permiso `nomina.preparar`: contador y encargado; solo personas): la base reúne el salario de los contratos (30 días o 2b proporcional), el auxilio de transporte hasta 2 SMMLV, jornales y destajo de tareas aprobadas (2a una vez por tarea) y jornadas aprobadas; el periodo queda en prenómina con quién la preparó y se publica `nomina.prenomina_preparada`. Correrla otra vez solo agrega lo que falta (`novedades_nuevas`). Estado, preparación y cierre del periodo son de solo lectura en el CRUD. Periodo cerrado o anulado: 422. Pendiente (PER-04): destajo de cuadrilla a cada miembro |
| NOM-03 | Registrar novedades manuales | 2 | Contador | CRUD `/api/v1/nomina/novedades/ {periodo, empleado, concepto, cantidad, valor_unitario, valor, observacion}` (escribir exige `nomina.preparar`): por la API solo entran novedades manuales (origen, tarea, jornada y ausencia son de solo lectura); sin valor, la base calcula cantidad × unitario. 3a periodo cerrado o anulado: no recibe ni corrige novedades (422; la corrección va en el periodo siguiente) |
| NOM-04 | Liquidar la nómina | 2 | Contador | `POST /api/v1/nomina/periodos/{id}/liquidar/` (permiso `nomina.liquidar`: administrador y contador; solo personas): la base liquida la prenómina (devengado, 4 % + 4 % del trabajador sobre la base salarial, neto y provisiones de prestaciones solo para contratos) y deja la causación en un comprobante en borrador (`comprobante` del periodo: 5105 contra 2370, 2505 y 2510) que el contador contabiliza con FIN-02 antes de cerrar; publica `nomina.liquidada`. 1a liquidar otra vez reemplaza todo. Desprendible: `/liquidaciones/` y `/liquidaciones/{id}/detalles/`. Sin prenómina o con la causación contabilizada: 422. Migración 047 |
| NOM-05 | Cerrar el periodo de nómina | 2 | Familia, Contador | `POST /api/v1/nomina/periodos/{id}/cerrar/` (permiso `nomina.cerrar`, ya sembrado: administrador, familia y contador; solo personas): cierra quien llama y aprueba quien contabilizó la causación de NOM-04 (FIN-02); la base aprueba las liquidaciones, congela el periodo y se publica `nomina.periodo_cerrado`. 2a la misma persona contabilizó y cierra («no puede ser quien contabilizó»), 2b sin causación contabilizada, periodo ya cerrado: 422; 2c agente: 403 (y la base lo rechaza). Migraciones 048 y 049. Ver «Pendientes» |
| NOM-06 | Preparar y aprobar los pagos de nómina | 2 | Contador, Familia | CRUD `/api/v1/nomina/pagos-nomina/ {liquidacion, medio, valor}` (escribir exige `nomina.preparar_pago`: solo contador; prepara quien llama), `POST /pagos-nomina/{id}/aprobar/` (`nomina.aprobar_pago`: administrador y familia), `POST /pagos-nomina/{id}/segunda-aprobacion/` (`nomina.segunda_aprobacion`: encargado) y `POST /pagos-nomina/{id}/pagar/ {referencia}` (`nomina.preparar_pago`); solo personas. La base: 1a no supera el neto, 2a quien prepara no aprueba, nadie aprueba su propio pago, la segunda es de una tercera persona y va después de la primera, 4a sobre `monto_doble_aprobacion` no se paga sin segunda; solo se pagan liquidaciones aprobadas (periodo cerrado) y un pago aprobado no cambia (422). Pagada por completo, la liquidación queda pagada; publica `nomina.pago_registrado`. Repetir da 422 sin cambiar nada: aprobar o dar la segunda aprobación otra vez (nadie sobrescribe una firma, `nomina.firmar_pago()`), pagar otra vez aun con la misma referencia (no es idempotente), y preparar otra vez crea otro pago que no pasa del neto. Migraciones 050 y 051 |
| NOM-07 | Generar la PILA y exportar al contador | 2 | Contador | `GET /api/v1/nomina/periodos/{id}/pila/` y `GET /periodos/{id}/exportar/?formato=csv\|excel` (permiso `nomina.exportar`: solo contador; solo personas). La PILA es un resumen de aportes en CSV por trabajador (`PILA_<codigo>.csv`: días, IBC, salud y pensión del trabajador; salud, pensión, ARL, caja, SENA e ICBF del empleador con tarifas en parámetros; total). La exportación trae las líneas de la liquidación por trabajador y concepto (`nomina_<codigo>.csv` o `.xlsx`). CSV en UTF-8 con BOM, «;» y coma decimal. Cada descarga queda en `planilla_pila` o `exportacion_nomina` con quién la hizo; el paso 2 (número de planilla y pago) se anota por el CRUD de planillas (`nomina.exportar`). Periodo sin cerrar: 422; siigo, world_office, helisa, otro o desconocido: 400; agente: 403. Migración 052 |
| NOM-08 | Transmitir la nómina electrónica | 2 · `nomina_electronica` | Contador | `POST /api/v1/nomina/periodos/{id}/transmitir/` (permiso `nomina.transmitir`: solo contador; solo personas): crea un documento por liquidación pagada y lo envía al proveedor (`guayacan/facturador.py`, como VTA-06); guarda CUNE, XML y respuesta y devuelve los documentos del periodo. Si el proveedor no responde queda pendiente y la tarea `transmitir-nomina` lo reenvía cada 15 minutos. 1a función apagada o régimen por definir, alguna liquidación sin pagar: 422 sin crear nada. 2a rechazado: transmitir otra vez crea un documento de `ajuste` solo para los rechazados; lo aceptado o rechazado no cambia. Transmitir otra vez no repite los aceptados. `/documentos-nomina-electronica/` es solo lectura. Agente: 403. Migración 053 |

## Permisos

Leer es abierto a quien tenga sesión; cada acción exige su permiso y una persona (los agentes reciben 403).

| Permiso | Roles | Qué deja hacer |
| --- | --- | --- |
| `nomina.configurar` | administrador, contador | Escribir conceptos de nómina (NOM-01) |
| `nomina.preparar` | contador, encargado de finca | Abrir periodos, preparar la prenómina y registrar novedades (NOM-02, NOM-03) |
| `nomina.liquidar` | administrador, contador | Liquidar y dejar la causación en borrador (NOM-04) |
| `nomina.cerrar` | administrador, familia, contador | Cerrar el periodo; aprueba quien contabilizó la causación (NOM-05) |
| `nomina.preparar_pago` | contador | Preparar pagos y registrar su referencia (NOM-06). Solo el contador: el administrador aprueba y no debe preparar |
| `nomina.aprobar_pago` | administrador, familia | Primera aprobación de un pago (NOM-06) |
| `nomina.segunda_aprobacion` | encargado de finca | Segunda aprobación de pagos sobre `monto_doble_aprobacion` (NOM-06). No incluye la primera: así nadie da las dos firmas |
| `nomina.exportar` | contador | Descargar la PILA y la exportación, y anotar el número de planilla (NOM-07) |
| `nomina.transmitir` | contador | Transmitir la nómina electrónica (NOM-08) |

## Pendientes

- 2026-12-12 · `nomina.periodo_cerrado` (NOM-05): pendiente de consumidor. Queda en el outbox; NOM-06 no lo necesita porque los pagos se preparan sobre liquidaciones aprobadas.
- PER-04: destajo de cuadrilla a cada miembro (NOM-02).
- 2026-12-12 · NOM-07: la PILA es un resumen CSV (decisión del usuario). Falta el TXT de la Resolución 2388 validado con un operador, la exoneración del art. 114-1 ET, la clase de riesgo ARL por trabajador, los topes de IBC, las plantillas de Siigo, World Office y Helisa, y guardar el archivo (hoy se genera al vuelo). Las tarifas del empleador se confirman con el contador.
- 2026-12-13 · NOM-08: el proveedor es el simulado de facturación (falta el adaptador real o el servicio gratuito de la DIAN, `dian_gratuito`). El ajuste es un documento nuevo del tipo `ajuste`, todavía sin el XML de nota de ajuste que referencia el CUNE anterior; armarlo con el proveedor.

## Tablas

| Tabla | Modelo | Ruta CRUD | Qué guarda |
| --- | --- | --- | --- |
| `nomina.concepto_nomina` | `ConceptoNomina` | `/api/v1/nomina/conceptos-nomina/` | Concepto de la nómina (salario, auxilio, horas extra, recargos, jornal, destajo, deducciones, aportes). La tarifa vive en nucleo.parametro, nunca en el código. |
| `nomina.periodo_nomina` | `PeriodoNomina` | `/api/v1/nomina/periodos-nomina/` | Periodo de pago. Cerrado no se edita; las correcciones van como nota de ajuste. Cierre con doble aprobación y nunca por un agente. |
| `nomina.novedad` | `Novedad` | `/api/v1/nomina/novedades/` | Hecho que se paga o descuenta en el periodo: salario fijo, jornales y destajo de tareas aprobadas, horas extra, ausencias, préstamos. |
| `nomina.liquidacion` | `Liquidacion` | `/api/v1/nomina/liquidaciones/` | Resultado del periodo para un trabajador: devengado, deducciones y neto. |
| `nomina.liquidacion_detalle` | `LiquidacionDetalle` | `/api/v1/nomina/liquidaciones/{id}/detalles/` | Línea de la liquidación por concepto. |
| `nomina.provision_prestacion` | `ProvisionPrestacion` | `/api/v1/nomina/provisiones-prestacion/` | Provisión mensual de cesantías, intereses, prima y vacaciones. |
| `nomina.documento_nomina_electronica` | `DocumentoNominaElectronica` | `/api/v1/nomina/documentos-nomina-electronica/` | Documento soporte de pago de nómina electrónica (uno por trabajador al mes). Se transmite por el servicio gratuito de la DIAN o un proveedor autorizado; se enciende con nomina_electronica. |
| `nomina.planilla_pila` | `PlanillaPila` | `/api/v1/nomina/planillas-pila/` | Archivo de la planilla de seguridad social para el operador de la PILA; el pago lo hace una persona. |
| `nomina.pago_nomina` | `PagoNomina` | `/api/v1/nomina/pagos-nomina/` | Pago de una liquidación (transferencia, Bre-B o efectivo). Lo prepara una persona y lo aprueba otra; nadie aprueba su propio pago. |
| `nomina.exportacion_nomina` | `ExportacionNomina` | `/api/v1/nomina/exportaciones-nomina/` | Archivo para el contador cuando lleva la nómina en su propio programa. |

## Reglas de la base que protegen esta app

- `nomina.aportes()`
- `nomina.causar()`
- `nomina.cerrar()`
- `nomina.concepto()`
- `nomina.firmar_pago()`
- `nomina.liquidar()`
- `nomina.preparar_documentos()`
- `nomina.marcar_pagada()`
- `nomina.preparar_prenomina()`
- `nomina.proteger_concepto()`
- `nomina.proteger_detalle_periodo()`
- `nomina.proteger_periodo()`
- `nomina.registrar_descarga()`
- `nomina.validar_documento_electronico()`
- `nomina.validar_novedad()`
- `nomina.validar_pago()`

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
