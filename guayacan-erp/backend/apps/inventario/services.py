"""Casos de uso del esquema inventario: una función por caso de uso.

POR QUÉ UNA CAPA DE SERVICIOS
Las vistas solo reciben y responden. La operación de negocio vive aquí para poder llamarla desde la API,
desde una tarea programada (Celery) o desde una prueba, siempre de la misma manera.

PATRÓN PARA CONSTRUIR CADA FUNCIÓN (ejemplo completo en docs/desarrollo/02_construir_un_caso_de_uso.md)
1. with transaction.atomic():  todo o nada; si algo falla no queda nada a medias.
2. Llamar la función de PostgreSQL que aplica la regla (están listadas en «Reglas en la base»).
   No repita la regla en Python: la base ya la valida y está probada.
3. Si la base rechaza, lanza un error con el mensaje en español; guayacan/errores.py lo convierte en
   una respuesta 422 o 409 para el usuario. No hace falta capturarlo aquí.
4. publicar(...) un evento si otros módulos o los agentes deben enterarse (patrón outbox).
5. Devolver el objeto o los datos que mostrará la respuesta.

Cada función está vacía (NotImplementedError) y su documentación resume la especificación.
Especificación completa: documento técnico (pestaña de casos de uso) y docs/casos-de-uso/."""
# publicar aún no se usa (las funciones están vacías); «noqa» evita el aviso del revisor
from django.db import connection, transaction

from guayacan.eventos import publicar  # noqa: F401

from . import models


def inv_02_recibir_lote_bodega_etiquetarlo(*, usuario, **datos):
    """INV-02 · Recibir un lote en bodega y etiquetarlo

    Actores: Operario de campo
    Fase 1
    Tablas: inventario.lote_inventario, inventario.etiqueta, inventario.movimiento_inventario
    Reglas en la base: inventario.preparar_lote() (condición de la bodega, código SKU-AAAAMMDD-n si no viene),
    inventario.estimar_vencimiento(), inventario.entrada_inicial() (kardex), inventario.huella_lote_creado(),
    inventario.etiquetar_lote() (etiqueta QR pendiente de imprimir); migración 032
    Endpoints: POST /api/v1/inventario/lotes-inventario/; PATCH /api/v1/inventario/etiquetas/{id}/ {impresa_en}
    Requerimientos: RF-06, RQ-27

    La base hace todo al insertar; se relee el lote para devolver lo que ella llenó (código, vencimiento, saldo).
    """
    with transaction.atomic():
        lote = models.LoteInventario.objects.create(**datos)
    lote.refresh_from_db()
    return lote


def inv_03_escanear_codigo_pesar_bascula(*, usuario, **datos):
    """INV-03 · Escanear un código y pesar con báscula

    Actores: Operario de campo, Vendedor; secundarios: Pasarela IoT local
    Fase 1
    Tablas: inventario.lectura_codigo, inventario.pesaje
    Reglas en la base: inventario.resolver_lectura() (etiqueta y resultado: ok, desconocido 2a, anulado, vencido, rechazado
    si se saca un lote que no se puede vender), inventario.exigir_peso_estable() (3b: un peso no estable no respalda una
    reserva ni una venta); migración 035
    Endpoints: POST /api/v1/inventario/lecturas-codigo/ {codigo_leido, accion}; POST /api/v1/inventario/pesajes/
    {peso_bruto_kg, tara_kg, estable, origen}
    Requerimientos: RF-06, RNF-03

    Registra la lectura (datos con codigo_leido) o el pesaje (datos con peso_bruto_kg, el neto lo calcula aquí). 3a: el
    peso digitado queda marcado con origen 'digitado'. Devuelve la fila releída con lo que llenó la base.
    """
    with transaction.atomic():
        if 'codigo_leido' in datos:
            fila = models.LecturaCodigo.objects.create(usuario_id=usuario.id, **datos)
        else:
            neto = datos['peso_bruto_kg'] - datos.get('tara_kg', 0)
            fila = models.Pesaje.objects.create(usuario_id=usuario.id, peso_neto_kg=neto, **datos)
    fila.refresh_from_db()
    return fila


def inv_04_registrar_merma_ajuste_traslado(*, usuario, lote_inventario, **datos):
    """INV-04 · Registrar merma, ajuste o traslado

    Actores: Operario de campo, Encargado de finca
    Fase 1
    Tablas: inventario.movimiento_inventario
    Reglas en la base: inventario.aplicar_movimiento() (con bloqueo de fila; merma con causa, y con observación si la
    causa es 'otro'; 4a no deja saldo negativo), inventario.proteger_cantidades(), nucleo.impedir_cambio() (4b: se
    corrige con el movimiento contrario); migración 033
    Endpoints: POST /api/v1/inventario/movimientos-inventario/ {lote_inventario, tipo, cantidad, causa_merma, observacion}
    Requerimientos: RQ-27

    El costo es el del lote y el documento es el propio lote (documento_tipo 'inv_04'). El traslado va aparte:
    trasladar_lote().
    """
    with transaction.atomic():
        return models.MovimientoInventario.objects.create(
            lote_inventario=lote_inventario, costo_unitario=lote_inventario.costo_unitario, documento_tipo='inv_04',
            documento_id=lote_inventario.id, usuario_id=usuario.id, **datos)


def trasladar_lote(*, usuario, lote_id, bodega):
    """INV-04 traslado: POST /api/v1/inventario/lotes-inventario/{id}/trasladar/ {bodega}. El lote completo cambia de
    bodega con inventario.trasladar_lote() (salida y entrada en el kardex; recalcula el vencimiento si cambia la
    condición). Devuelve el lote."""
    with transaction.atomic():
        with connection.cursor() as cur:
            cur.execute('select inventario.trasladar_lote(%s, %s)', [lote_id, bodega.id])
    return models.LoteInventario.objects.get(pk=lote_id)


def inv_05_hacer_conteo_fisico(*, usuario, **datos):
    """INV-05 · Hacer un conteo físico

    Actores: Operario de campo, Encargado de finca
    Fase 1
    Tablas: inventario.conteo_fisico, inventario.conteo_detalle
    Reglas en la base: formato y permisos de DRF
    Endpoints: CRUD de sus tablas
    Requerimientos: RQ-27

    Parámetros: usuario (quien hace la petición) y **datos (lo que validó el serializer).
    """
    # Por construir. Pasos sugeridos para INV-05:
    # 1. with transaction.atomic():
    # 3. Guardar con el serializer (el CRUD ya lo hace) o con models.<Clase>.objects.create(...)
    # 4. publicar('inventario.<hecho>', '<esquema.tabla>', id, {...}) si otros módulos deben enterarse
    # 5. Devolver el resultado para la respuesta
    raise NotImplementedError('INV-05: por construir')


def inv_06_vigilar_vencimientos_liquidar(*, usuario, **datos):
    """INV-06 · Vigilar vencimientos y liquidar

    Actores: Tareas programadas, Vendedor; secundarios: Asesor virtual (IA)
    Fase 1
    Tablas: inventario.lote_inventario
    Reglas en la base: inventario.marcar_vencidos(), inventario.v_alertas_vencimiento
    Endpoints: GET /api/v1/inventario/alertas-vencimiento/
    Requerimientos: RQ-27

    Parámetros: usuario (quien hace la petición) y **datos (lo que validó el serializer).
    """
    # Por construir. Pasos sugeridos para INV-06:
    # 1. with transaction.atomic():
    # 3. Llamar a la base: inventario.marcar_vencidos(), inventario.v_alertas_vencimiento
    # 4. publicar('inventario.<hecho>', '<esquema.tabla>', id, {...}) si otros módulos deben enterarse
    # 5. Devolver el resultado para la respuesta
    raise NotImplementedError('INV-06: por construir')


def inv_07_vigilar_cadena_frio_decidir_sobre(*, usuario, bloqueo, decision, observacion):
    """INV-07 · Vigilar la cadena de frío y decidir sobre un lote bloqueado

    Actores: Encargado de finca; secundarios: Pasarela IoT local, Tareas programadas
    Fase 2 · función cadena_frio_finca
    Tablas: inventario.excursion_temperatura, inventario.bloqueo_lote, inventario.vehiculo
    Reglas en la base: inventario.evaluar_excursion() (pasos 1-2: bloquea al pasar la tolerancia), inventario.aplicar_bloqueo()
    (3a solo una persona, 3b la decisión no cambia, lleva observación, descartar crea la merma, con el retiro abierto no
    se libera; migración 034)
    Endpoints: POST /api/v1/inventario/bloqueos-lote/{id}/decidir/ {decision, observacion}
    Requerimientos: RQ-27

    Pasos 3 y 4: la base registra quién y cuándo decidió. Devuelve el bloqueo.
    """
    with transaction.atomic():
        bloqueo.decision, bloqueo.observacion = decision, observacion
        bloqueo.save(update_fields=['decision', 'observacion'])
    bloqueo.refresh_from_db()
    return bloqueo
