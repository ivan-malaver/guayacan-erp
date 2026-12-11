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

from django.db import connection, transaction
from django.utils import timezone

from guayacan.db import consultar
from guayacan.eventos import publicar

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
    Reglas en la base: inventario.congelar_conteo() (paso 1: al abrir congela lo que dice el sistema de cada lote; un
    conteo abierto por bodega), inventario.preparar_detalle_conteo() (2a hallazgo; solo se cuenta en curso),
    inventario.proteger_conteo(), inventario.cerrar_conteo() (todo contado), inventario.ajustar_conteo(); migración 036
    Endpoints: POST /api/v1/inventario/conteos/ {bodega}; POST /conteos/{id}/detalles/ {lote_inventario, cantidad_contada};
    POST /conteos/{id}/cerrar/; POST /conteos/{id}/ajustar/
    Requerimientos: RQ-27

    Paso 1: abre el conteo de la bodega con el usuario como responsable y la fecha de hoy. Devuelve el conteo.
    """
    with transaction.atomic():
        conteo = models.ConteoFisico.objects.create(responsable_id=usuario.id, fecha=timezone.localdate(), **datos)
    conteo.refresh_from_db()
    return conteo


def contar_lote(*, conteo_id, lote_inventario, cantidad_contada, **datos):
    """INV-05 paso 2: registra lo contado de un lote. Si el lote ya está en el conteo (congelado al abrir) actualiza su
    cantidad; si no, la base lo agrega (hallazgo si es de otra bodega). Devuelve el detalle."""
    with transaction.atomic():
        detalle, _ = models.ConteoDetalle.objects.update_or_create(
            conteo_fisico_id=conteo_id, lote_inventario=lote_inventario, defaults={'cantidad_contada': cantidad_contada, **datos})
    detalle.refresh_from_db()
    return detalle


def cerrar_conteo(*, conteo):
    """INV-05 paso 3: cierra el conteo (la base exige todo contado). Devuelve el conteo con sus diferencias."""
    with transaction.atomic():
        with connection.cursor() as cur:
            cur.execute('select inventario.cerrar_conteo(%s)', [conteo.id])
    conteo.refresh_from_db()
    return conteo


def ajustar_conteo(*, conteo):
    """INV-05 paso 4: el encargado aprueba; la base crea un ajuste por diferencia (los hallazgos no) y deja el conteo
    ajustado. Publica inventario.conteo_ajustado para finanzas. Devuelve el conteo."""
    with transaction.atomic():
        with connection.cursor() as cur:
            cur.execute('select inventario.ajustar_conteo(%s)', [conteo.id])
            ajustes = cur.fetchone()[0]
        publicar('inventario.conteo_ajustado', 'inventario.conteo_fisico', conteo.id, {'bodega_id': conteo.bodega_id, 'ajustes': ajustes})
    conteo.refresh_from_db()
    return conteo


def inv_06_vigilar_vencimientos_liquidar(*, usuario, semaforo=None):
    """INV-06 · Vigilar vencimientos y liquidar

    Actores: Tareas programadas, Vendedor; secundarios: Asesor virtual (IA)
    Fase 1
    Tablas: inventario.lote_inventario
    Reglas en la base: inventario.marcar_vencidos() (paso 1, tarea diaria 'marcar-vencidos' en config/celery.py),
    inventario.v_alertas_vencimiento (paso 2 semáforo, paso 3 precio de liquidación con descuento_por_vencer_pct),
    inventario.puede_venderse() (2a: el catálogo ya no ofrece lo rojo)
    Endpoints: GET /api/v1/inventario/alertas-vencimiento/?semaforo=verde|amarillo|rojo
    Requerimientos: RQ-27

    Devuelve las alertas de la finca de la sesión (la vista es security_invoker), lo más urgente primero.
    """
    return consultar('select * from inventario.v_alertas_vencimiento where %s::text is null or semaforo = %s '
                     'order by fecha_limite_venta, codigo_lote', [semaforo, semaforo])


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
