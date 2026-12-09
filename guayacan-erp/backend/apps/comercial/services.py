"""Casos de uso del esquema comercial: una función por caso de uso.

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
import json
import logging
import uuid
from decimal import Decimal

from django.db import connection, transaction
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError

from guayacan.db import consultar
from guayacan.eventos import publicar
from guayacan.facturador import facturador
from guayacan.pasarela import pasarela

from . import models

log = logging.getLogger(__name__)


def vta_01_gestionar_listas_precios_vigencia(*, usuario, lista_precios, producto, precio_unitario, incluye_iva=True,
                                             confirmar=False):
    """VTA-01 · Gestionar listas y precios con vigencia

    Actores: Administrador
    Fase 1
    Tablas: comercial.lista_precios, comercial.precio_producto
    Reglas en la base: ux_precio_vigente (un solo precio vigente por producto y lista)
    Endpoints: CRUD de sus tablas; POST /api/v1/comercial/precios-producto/ cierra el vigente y crea el nuevo
    Requerimientos: RF-09

    El precio rige desde que se guarda (decisión del usuario, 8 dic 2026). Sin confirmar=True responde 400 con los
    avisos de 2a (margen sobre el costo estándar, sin IVA, menor que margen_minimo_venta) y 2b (cambio mayor que
    variacion_maxima_precio). Devuelve el precio nuevo.
    """
    with transaction.atomic():
        vigente = models.PrecioProducto.objects.select_for_update().filter(
            producto=producto, lista_precios=lista_precios, vigente_hasta__isnull=True).first()
        if not confirmar:
            fila = consultar("select nucleo.parametro_valor('variacion_maxima_precio') as tope, "
                             "nucleo.parametro_valor('margen_minimo_venta') as margen, "
                             "(select material_directo + mano_obra_directa + cif from finanzas.costo_estandar "
                             " where producto_id = %s and vigente_desde <= current_date order by vigente_desde desc limit 1) as costo",
                             [producto.id])[0]
            avisos = []
            if vigente and fila['tope'] is not None and vigente.precio_unitario:
                variacion = abs(precio_unitario - vigente.precio_unitario) / vigente.precio_unitario * 100
                if variacion > fila['tope']:
                    avisos.append(f'El cambio es de {variacion:.1f} % y el máximo es {fila["tope"]} %')
            if fila['costo'] and fila['margen'] is not None:
                sin_iva = precio_unitario / (1 + producto.tarifa_iva / 100) if incluye_iva else precio_unitario
                margen = (sin_iva - fila['costo']) / fila['costo'] * 100
                if margen < fila['margen']:
                    avisos.append(f'El margen sobre el costo es {margen:.1f} % y el mínimo es {fila["margen"]} %')
            if avisos:
                raise ValidationError({'confirmar': avisos + ['Envíe confirmar=true para aplicarlo de todos modos']})
        ahora = timezone.now()
        if vigente:
            vigente.vigente_hasta = ahora
            vigente.save(update_fields=['vigente_hasta'])
        nuevo = models.PrecioProducto.objects.create(lista_precios=lista_precios, producto=producto, precio_unitario=precio_unitario,
                                                     incluye_iva=incluye_iva, vigente_desde=ahora, aprobado_por_id=usuario.id)
        # el mismo evento que publica comercial.aplicar_propuesta_precio() (VTA-02)
        publicar('precio.aplicado', 'comercial.precio_producto', nuevo.id,
                 {'producto_id': producto.id, 'precio': precio_unitario, 'confirmado': confirmar})
    return nuevo


def _decidir_propuesta(propuesta_id, usuario, estado, comentario):
    """VTA-02: marca la decisión en la propuesta y en su solicitud de la bandeja (ia.solicitud_aprobacion).
    Solo se decide una propuesta pendiente y sin vencer (3b). Llamar dentro de transaction.atomic()."""
    propuesta = models.PropuestaPrecio.objects.select_for_update().filter(pk=propuesta_id).first()
    if not propuesta:
        raise NotFound(f'No hay propuesta {propuesta_id}')
    if propuesta.estado != 'pendiente':
        raise ValidationError({'estado': f'La propuesta ya está {propuesta.estado}'})
    if propuesta.vence_en < timezone.now():
        raise ValidationError({'estado': f'La propuesta venció el {timezone.localtime(propuesta.vence_en):%Y-%m-%d %H:%M}'})
    propuesta.estado, propuesta.revisado_por_id, propuesta.revisado_en, propuesta.comentario_revision = (
        estado, usuario.id, timezone.now(), comentario)
    propuesta.save(update_fields=['estado', 'revisado_por', 'revisado_en', 'comentario_revision'])
    with connection.cursor() as cur:
        cur.execute("update ia.solicitud_aprobacion set estado = %s, resuelto_por = %s, resuelto_en = now(), motivo = %s "
                    "where entidad = 'comercial.propuesta_precio' and entidad_id = %s and estado = 'pendiente'",
                    ['ejecutada' if estado == 'aprobada' else estado, usuario.id, comentario, propuesta.id])
    return propuesta


def vta_02_proponer_aprobar_cambio_precio(*, usuario, propuesta_id, comentario=''):
    """VTA-02 · Proponer y aprobar un cambio de precio

    Actores: Administrador; secundarios: Analista de mercados (IA)
    Fase 1
    Tablas: comercial.propuesta_precio, ia.solicitud_aprobacion
    Reglas en la base: comercial.aplicar_propuesta_precio() (cierra el precio vigente, crea el nuevo y publica
    precio.aplicado; lo confirmado, reservado o facturado conserva su precio congelado en pedido_detalle)
    Endpoints: POST /api/v1/comercial/propuestas-precio/{id}/aprobar/; .../{id}/rechazar/ (3a)
    Requerimientos: RF-09, RQ-23

    El agente crea la propuesta pendiente (CRUD o herramienta proponer_precio); una persona la aprueba y la base
    aplica el precio. Devuelve la propuesta aplicada.
    """
    with transaction.atomic():
        propuesta = _decidir_propuesta(propuesta_id, usuario, 'aprobada', comentario or None)
        with connection.cursor() as cur:
            cur.execute('select comercial.aplicar_propuesta_precio(%s)', [propuesta.id])
        propuesta.refresh_from_db()
    return propuesta


def rechazar_propuesta_precio(*, usuario, propuesta_id, motivo):
    """VTA-02 3a · Rechazo con motivo: el evento comercial.propuesta_precio_rechazada lleva el motivo al agente para
    que mejore sus propuestas. Devuelve la propuesta rechazada."""
    with transaction.atomic():
        propuesta = _decidir_propuesta(propuesta_id, usuario, 'rechazada', motivo)
        publicar('comercial.propuesta_precio_rechazada', 'comercial.propuesta_precio', propuesta.id,
                 {'motivo': motivo, 'agente_id': propuesta.agente_id, 'producto_id': propuesta.producto_id,
                  'precio_propuesto': str(propuesta.precio_propuesto)})
    return propuesta


def crear_pedido(*, usuario, **datos):
    """VTA-03 paso 1 · El pedido nace en borrador con número PED-<id> (único por finca, sin secuencia aparte)."""
    with transaction.atomic():
        pedido = models.Pedido.objects.create(numero=uuid.uuid4().hex[:20], **datos)  # provisional: el id aún no existe
        pedido.numero = f'PED-{pedido.pk}'
        pedido.save(update_fields=['numero'])
        pedido.refresh_from_db()
    return pedido


def _en_borrador(pedido_id):
    """El pedido bloqueado para cambiarlo; solo en borrador se tocan sus datos y sus líneas (4c)."""
    pedido = models.Pedido.objects.select_for_update().filter(pk=pedido_id).first()
    if not pedido:
        raise NotFound(f'No hay pedido {pedido_id}')
    if pedido.estado != 'borrador':
        raise ValidationError({'estado': f'El pedido {pedido.numero} está {pedido.estado}: ya no se puede cambiar'})
    return pedido


def actualizar_pedido(*, usuario, pedido_id, **datos):
    """VTA-03 · Cambiar cliente, canal o entrega mientras el pedido está en borrador."""
    with transaction.atomic():
        pedido = _en_borrador(pedido_id)
        for campo, valor in datos.items():
            setattr(pedido, campo, valor)
        pedido.save()
        pedido.refresh_from_db()
    return pedido


def _precio_vigente(cliente, producto):
    """Precio vigente del producto en la lista del cliente (o PUBLICO); 400 si no hay."""
    lista = cliente.lista_precios_id or models.ListaPrecios.objects.filter(codigo='PUBLICO').values_list('id', flat=True).first()
    precio = models.PrecioProducto.objects.filter(producto=producto, lista_precios_id=lista, vigente_hasta__isnull=True).first()
    if not precio:
        raise ValidationError({'producto': f'{producto.nombre} no tiene precio vigente en la lista del cliente'})
    return precio


def guardar_linea(*, usuario, pedido_id, linea=None, **datos):
    """VTA-03 pasos 1-2 · Crea o cambia una línea con el precio vigente de la lista del cliente (o PUBLICO).

    El usuario envía producto, cantidad y descuento; precio, IVA del producto y total los pone esta función. Al editar
    la línea se vuelve a tomar el precio vigente: así se resuelve el 4b («actualícelo antes de confirmar»).
    """
    with transaction.atomic():
        pedido = _en_borrador(pedido_id)
        linea = linea or models.PedidoDetalle(pedido=pedido)
        for campo, valor in datos.items():
            setattr(linea, campo, valor)
        precio = _precio_vigente(pedido.cliente, linea.producto)
        linea.precio_producto = precio
        linea.precio_unitario = precio.precio_unitario
        linea.tarifa_iva = linea.producto.tarifa_iva
        linea.total_linea = linea.cantidad * precio.precio_unitario - linea.descuento
        linea.save()
        linea.refresh_from_db()
    return linea


def vta_03_tomar_confirmar_pedido(*, usuario, pedido_id):
    """VTA-03 · Tomar y confirmar un pedido

    Actores: Vendedor, Cliente; secundarios: Asesor virtual (IA)
    Fase 1
    Tablas: comercial.pedido, comercial.pedido_detalle, comercial.reserva_lote
    Reglas en la base: inventario.reservar_fefo(), comercial.confirmar_pedido(), inventario.puede_venderse()
    Endpoints: POST /api/v1/comercial/pedidos/{id}/confirmar/ (el borrador y sus líneas son el CRUD)
    Requerimientos: RF-10, RQ-27

    La base valida estado (4c), crédito, precio vigente (4b) e inventario (4a, sin reservas a medias), reserva por
    FEFO, congela los totales y publica pedido.confirmado; quien avisa al cliente por su canal escucha ese evento.
    Devuelve el pedido confirmado.
    """
    with transaction.atomic():
        if not models.Pedido.objects.filter(pk=pedido_id).exists():
            raise NotFound(f'No hay pedido {pedido_id}')
        with connection.cursor() as cur:
            cur.execute('select comercial.confirmar_pedido(%s)', [pedido_id])
    return models.Pedido.objects.get(pk=pedido_id)


def cancelar_pedido(*, usuario, pedido_id):
    """VTA-03 5a · Cancelar antes de despachar: comercial.cancelar_pedido() libera las reservas; después de despachar
    la base lo rechaza (solo hay devolución). Devuelve el pedido cancelado."""
    with transaction.atomic():
        if not models.Pedido.objects.filter(pk=pedido_id).exists():
            raise NotFound(f'No hay pedido {pedido_id}')
        with connection.cursor() as cur:
            cur.execute('select comercial.cancelar_pedido(%s)', [pedido_id])
    return models.Pedido.objects.get(pk=pedido_id)


def vta_04_vender_finca_feria_sin_conexion(*, usuario, **datos):
    """VTA-04 · Vender en la finca o en la feria sin conexión

    Actores: Vendedor
    Fase 2
    Tablas: comercial.pedido, comercial.pago
    Reglas en la base: formato y permisos de DRF
    Endpoints: CRUD de sus tablas
    Requerimientos: RF-12, RNF-03

    Parámetros: usuario (quien hace la petición) y **datos (lo que validó el serializer).
    """
    # Por construir. Pasos sugeridos para VTA-04:
    # 1. with transaction.atomic():
    # 3. Guardar con el serializer (el CRUD ya lo hace) o con models.<Clase>.objects.create(...)
    # 4. publicar('comercial.<hecho>', '<esquema.tabla>', id, {...}) si otros módulos deben enterarse
    # 5. Devolver el resultado para la respuesta
    raise NotImplementedError('VTA-04: por construir')


def vta_05_despachar_entregar_pedido(*, usuario, pedido_id, lotes, responsable, vehiculo=None):
    """VTA-05 · Despachar y entregar un pedido

    Actores: Operario de campo, Vendedor; secundarios: Pasarela IoT local
    Fase 1
    Tablas: comercial.entrega, comercial.reserva_lote, inventario.movimiento_inventario
    Reglas en la base: comercial.despachar_pedido(), comercial.huella_despacho(), ck_entrega_cierre (migración 017)
    Endpoints: POST /api/v1/comercial/pedidos/{id}/despachar/; POST /api/v1/comercial/entregas/{id}/estado/
    Requerimientos: RF-10, RQ-27

    Parámetros: usuario, pedido_id, lotes (códigos de lote que escaneó el operario al empacar), responsable y vehiculo.
    Sale exactamente lo reservado: si sobra o falta un lote escaneado, no se despacha (1a). La base descuenta las
    reservas en el kardex, deja la huella de cada lote y pasa el pedido a despachado (solo si estaba confirmado).
    Devuelve (pedido, entrega): la entrega queda programada; la siguen cambiar_estado_entrega().
    """
    with transaction.atomic():
        pedido = models.Pedido.objects.select_for_update().filter(pk=pedido_id).first()
        if not pedido:
            raise NotFound(f'No hay pedido {pedido_id}')
        if pedido.estado in ('confirmado', 'en_preparacion'):  # en otro estado la base explica por qué no sale
            reservados = set(models.ReservaLote.objects.filter(pedido_detalle__pedido=pedido, estado='reservada')
                             .values_list('lote_inventario__codigo_lote', flat=True))
            sobran, faltan = sorted(set(lotes) - reservados), sorted(reservados - set(lotes))
            if sobran or faltan:
                raise ValidationError({'lotes': f'No coincide con lo reservado. Sobran: {", ".join(sobran) or "ninguno"}; '
                                                f'faltan: {", ".join(faltan) or "ninguno"}'})
        with connection.cursor() as cur:
            cur.execute('select comercial.despachar_pedido(%s)', [pedido_id])
        entrega = models.Entrega.objects.create(pedido=pedido, responsable=responsable, vehiculo=vehiculo)
        pedido.refresh_from_db()
    return pedido, entrega


# Cómo sigue una entrega: programada -> en_ruta -> entregada o fallida (la fallida se reprograma con otra entrega)
SIGUIENTE_ENTREGA = {'programada': ('en_ruta',), 'en_ruta': ('entregada', 'fallida')}


def cambiar_estado_entrega(*, usuario, entrega_id, estado, evidencia_url=None, motivo_falla=None):
    """VTA-05 paso 3 · El conductor marca la entrega en ruta y luego entregada (el pedido queda entregado y se publica
    comercial.pedido_entregado) o fallida (3a:
    se reprograma con una entrega nueva). La base exige la foto o firma al entregar y el motivo al fallar.
    Devuelve la entrega."""
    with transaction.atomic():
        entrega = models.Entrega.objects.select_for_update().filter(pk=entrega_id).first()
        if not entrega:
            raise NotFound(f'No hay entrega {entrega_id}')
        if estado not in SIGUIENTE_ENTREGA.get(entrega.estado, ()):
            raise ValidationError({'estado': f'Una entrega {entrega.estado} no pasa a {estado}'})
        ahora = timezone.now()
        entrega.estado = estado
        if estado == 'en_ruta':
            entrega.fecha_salida = ahora
        elif estado == 'entregada':
            entrega.fecha_entrega, entrega.evidencia_url = ahora, evidencia_url
        else:
            entrega.motivo_falla = motivo_falla
        entrega.save()
        if estado == 'entregada':
            models.Pedido.objects.filter(pk=entrega.pedido_id).update(estado='entregado')
            # VTA-06 (facturar) y el aviso al cliente escuchan este evento
            publicar('comercial.pedido_entregado', 'comercial.pedido', entrega.pedido_id,
                     {'entrega_id': entrega.id, 'fecha_entrega': entrega.fecha_entrega.isoformat(), 'evidencia_url': entrega.evidencia_url})
        elif estado == 'fallida':
            models.Entrega.objects.create(pedido_id=entrega.pedido_id, responsable=entrega.responsable, vehiculo_id=entrega.vehiculo_id)
    return entrega


def vta_06_facturar_electronicamente(*, usuario, pedido_id):
    """VTA-06 · Facturar electrónicamente

    Actores: Tareas programadas; secundarios: DIAN
    Fase 1
    Tablas: comercial.factura
    Reglas en la base: comercial.facturar_pedido() (consecutivo de la resolución vigente en parámetros, la IA no
    factura), comercial.preparar_factura() (saldo y vencimiento), comercial.proteger_factura() (migración 019)
    Endpoints: POST /api/v1/comercial/pedidos/{id}/facturar/; tarea guayacan.tareas.facturar_pedidos
    Requerimientos: RNF-13

    Parámetros: usuario (None si la factura la tarea programada) y pedido_id.
    La base crea la factura con los precios congelados del pedido (despachado, o confirmado si es de contado) y publica
    comercial.factura_emitida (FIN-02 hará el comprobante contable); luego se envía a la DIAN.
    Devuelve la factura.
    """
    with transaction.atomic():
        if not models.Pedido.objects.filter(pk=pedido_id).exists():
            raise NotFound(f'No hay pedido {pedido_id}')
        with connection.cursor() as cur:
            cur.execute('select comercial.facturar_pedido(%s)', [pedido_id])
            factura = models.Factura.objects.get(pk=cur.fetchone()[0])
        publicar('comercial.factura_emitida', 'comercial.factura', factura.id,
                 {'factura': f'{factura.prefijo}-{factura.numero}', 'pedido_id': pedido_id, 'cliente_id': factura.cliente_id,
                  'subtotal': str(factura.subtotal), 'iva': str(factura.iva), 'total': str(factura.total), 'forma_pago': factura.forma_pago})
    return enviar_factura_dian(factura_id=factura.id)


def enviar_factura_dian(*, factura_id):
    """VTA-06 pasos 3 y 4 · Envía una factura pendiente al proveedor tecnológico. Aceptada: guarda CUFE, XML y PDF y
    publica comercial.factura_aceptada (quien la manda al cliente por correo o WhatsApp lo escucha). Rechazada (3a):
    guarda el motivo, la base deja el saldo en cero y se publica comercial.factura_rechazada. Si el proveedor no
    responde, queda pendiente y la tarea programada la reenvía. Devuelve la factura."""
    with transaction.atomic():
        factura = models.Factura.objects.select_for_update().get(pk=factura_id)
        if factura.estado_dian != 'pendiente':
            return factura
        try:
            respuesta = facturador().emitir(factura)
        except Exception:  # noqa: BLE001  proveedor caído: se reintenta en la próxima pasada de la tarea
            log.exception('No se pudo enviar a la DIAN la factura %s-%s', factura.prefijo, factura.numero)
            return factura
        if respuesta['estado'] == 'aceptada':
            factura.estado_dian, factura.cufe = 'aceptada', respuesta['cufe']
            factura.xml_url, factura.pdf_url = respuesta['xml_url'], respuesta['pdf_url']
            factura.save(update_fields=['estado_dian', 'cufe', 'xml_url', 'pdf_url'])
            publicar('comercial.factura_aceptada', 'comercial.factura', factura.id,
                     {'cliente_id': factura.cliente_id, 'pdf_url': factura.pdf_url, 'xml_url': factura.xml_url})
        else:
            factura.estado_dian, factura.motivo_rechazo = 'rechazada', respuesta['motivo']
            factura.save(update_fields=['estado_dian', 'motivo_rechazo'])
            publicar('comercial.factura_rechazada', 'comercial.factura', factura.id,
                     {'pedido_id': factura.pedido_id, 'motivo': factura.motivo_rechazo})
        factura.refresh_from_db()  # el saldo de una rechazada lo pone la base
    return factura


def facturar_pendientes():
    """VTA-06 · Lo que hace la tarea programada en una finca: factura los pedidos despachados o entregados que no
    tienen factura vigente y reenvía a la DIAN las que quedaron pendientes. Devuelve cuántos pedidos facturó."""
    con_factura = models.Factura.objects.filter(pedido__isnull=False).exclude(estado_dian='rechazada').values('pedido_id')
    por_facturar = list(models.Pedido.objects.filter(estado__in=('despachado', 'entregado')).exclude(id__in=con_factura)
                        .values_list('id', flat=True))
    for pedido_id in por_facturar:
        vta_06_facturar_electronicamente(usuario=None, pedido_id=pedido_id)
    # Las facturas de adopción (sin pedido) esperan la resolución propia de la adopción (TODO(DIAN) en adopcion)
    for factura_id in models.Factura.objects.filter(pedido__isnull=False, estado_dian='pendiente').values_list('id', flat=True):
        enviar_factura_dian(factura_id=factura_id)
    return len(por_facturar)


def vta_07_registrar_confirmar_pago(*, usuario, pago_id):
    """VTA-07 · Registrar y confirmar un pago

    Actores: Vendedor, Contador; secundarios: Pasarela de pagos
    Fase 1
    Tablas: comercial.pago
    Reglas en la base: comercial.aplicar_pago() (un agente no confirma; pendiente -> confirmado -> reversado; lo
    confirmado no se edita, migración 018), comercial.actualizar_mora()
    Endpoints: POST /api/v1/comercial/pagos/ (pendiente, CRUD); POST /api/v1/comercial/pagos/{id}/confirmar/;
    POST /api/v1/comercial/pagos/{id}/reversar/; POST /api/v1/pagos/webhook/ (referencia PED-<id>)
    Requerimientos: RF-21

    El vendedor registra el pago pendiente por el CRUD; el contador lo confirma al verlo en la cuenta. La base lo
    descuenta del saldo de la factura y, si el cliente queda al día, se le levanta el bloqueo por mora.
    Devuelve el pago confirmado.
    """
    with transaction.atomic():
        pago = models.Pago.objects.select_for_update().filter(pk=pago_id).first()
        if not pago:
            raise NotFound(f'No hay pago {pago_id}')
        if pago.estado != 'pendiente':  # sin esto, confirmar otra vez reescribiría quién lo confirmó
            raise ValidationError({'estado': f'El pago ya está {pago.estado}'})
        pago.estado, pago.confirmado_por_id = 'confirmado', usuario.id
        pago.save(update_fields=['estado', 'confirmado_por'])
        with connection.cursor() as cur:
            cur.execute('select comercial.actualizar_mora()')
    return pago


def reversar_pago(*, usuario, pago_id, motivo):
    """VTA-07 3a · Pago reversado (el banco lo devolvió, era falso): el saldo vuelve a la factura y se avisa al
    vendedor con el evento comercial.pago_reversado. Solo se reversa un pago confirmado. Devuelve el pago."""
    with transaction.atomic():
        pago = models.Pago.objects.select_for_update().filter(pk=pago_id).first()
        if not pago:
            raise NotFound(f'No hay pago {pago_id}')
        if pago.estado != 'confirmado':  # sin esto, reversar otra vez repetiría el aviso al vendedor
            raise ValidationError({'estado': f'Solo se reversa un pago confirmado; este está {pago.estado}'})
        if pago.medio == 'compensacion_permuta':  # la permuta no se borra: la factura volvería a deber lo ya compensado
            raise ValidationError({'medio': 'Una compensación de permuta no se reversa'})
        pago.estado = 'reversado'
        pago.save(update_fields=['estado'])
        with connection.cursor() as cur:
            cur.execute('select comercial.actualizar_mora()')
        publicar('comercial.pago_reversado', 'comercial.pago', pago.id,
                 {'motivo': motivo, 'valor': str(pago.valor), 'pedido_id': pago.pedido_id, 'factura_id': pago.factura_id})
    return pago


def confirmar_pago_pasarela(*, referencia, estado, id_transaccion, valor):
    """VTA-07 1a · Aviso de la pasarela (webhook) para un pedido PED-<id>, con la firma ya verificada y la finca fijada.

    aprobado: queda un pago confirmado sin intervención (a la factura del pedido, si ya tiene). rechazado: se avisa al
    vendedor (comercial.pago_rechazado). Un aviso repetido no crea otro pago. Devuelve el pago, o None si se rechazó.
    """
    numero = referencia.split(':', 1)[1]
    pedido = models.Pedido.objects.filter(numero=numero).first()
    if not pedido:
        raise NotFound(f'No hay pedido {numero}')
    repetido = models.Pago.objects.filter(id_transaccion_pasarela=id_transaccion).first()
    if repetido:
        return repetido  # la pasarela reenvía avisos
    if estado == 'rechazado':
        publicar('comercial.pago_rechazado', 'comercial.pedido', pedido.id, {'numero': numero, 'id_transaccion': id_transaccion})
        return None
    with transaction.atomic():
        pago = models.Pago.objects.create(pedido=pedido, factura=models.Factura.objects.filter(pedido=pedido).first(),
                                          fecha=timezone.now(), valor=valor, medio='pasarela', proveedor_pasarela=pasarela().proveedor,
                                          id_transaccion_pasarela=id_transaccion, referencia=referencia, estado='confirmado')
        with connection.cursor() as cur:
            cur.execute('select comercial.actualizar_mora()')
    return pago


def vta_08_vender_credito_controlar_cartera(*, usuario, cliente_id=None):
    """VTA-08 · Vender a crédito y controlar la cartera

    Actores: Contador, Vendedor; secundarios: Correo y SMS
    Fase 2 · función venta_credito
    Tablas: comercial.factura, terceros.cliente
    Reglas en la base: comercial.confirmar_pedido() (cupo con facturas y pedidos a crédito sin facturar, mora),
    comercial.proteger_credito() (cupo y plazo con permiso), comercial.actualizar_mora() y
    comercial.recordar_vencimientos() (tareas diarias), vista comercial.v_cartera (migración 020)
    Endpoints: GET /api/v1/comercial/cartera/?cliente=<id>
    Requerimientos: RF-11

    La venta a crédito es VTA-03 con forma_pago credito: la base la controla al confirmar. Este caso consulta la
    cartera por edades. Devuelve {'resumen': {edad: saldo}, 'total', 'facturas'} (las de más mora primero).
    """
    with connection.cursor() as cur:
        cur.execute("select nucleo.exigir_funcion('venta_credito')")
    facturas = consultar('select cliente_id, cliente, factura_id, factura, fecha_emision, fecha_vencimiento, total, saldo, dias_mora, edad '
                         'from comercial.v_cartera where %s::bigint is null or cliente_id = %s '
                         'order by dias_mora desc, fecha_vencimiento, factura_id', [cliente_id, cliente_id])
    resumen = {edad: Decimal(0) for edad in ('al_dia', '1_30', '31_60', '61_90', 'mas_90')}
    for f in facturas:
        resumen[f['edad']] += f['saldo']
    return {'resumen': resumen, 'total': sum(resumen.values()), 'facturas': facturas}


def vta_09_generar_pedidos_recurrentes(*, fecha=None):
    """VTA-09 · Generar pedidos recurrentes

    Actores: Tareas programadas, Vendedor
    Fase 2 · función pedidos_recurrentes
    Tablas: comercial.pedido_recurrente, comercial.pedido_recurrente_detalle
    Reglas en la base: comercial.generar_pedidos_recurrentes()
    Endpoints: CRUD de sus tablas
    Requerimientos: RF-10

    Parámetros: fecha (por omisión hoy). Devuelve cuántos pedidos creó en borrador.
    La corre la tarea diaria (config/celery.py, 'pedidos-recurrentes'). La base crea cada pedido que toca con los precios
    vigentes y corre la próxima fecha; con la función apagada no genera nada (2a). El vendedor confirma con VTA-03.
    """
    with transaction.atomic(), connection.cursor() as cur:
        cur.execute('select comercial.generar_pedidos_recurrentes(coalesce(%s, current_date))', [fecha])
        return cur.fetchone()[0]


def guardar_linea_recurrente(serializer):
    """VTA-09 paso 1 · Una línea sin precio vigente en la lista del cliente haría fallar la tarea de toda la finca:
    se rechaza al configurarla (400)."""
    datos = serializer.validated_data
    recurrente = datos.get('pedido_recurrente') or serializer.instance.pedido_recurrente
    _precio_vigente(recurrente.cliente, datos.get('producto') or serializer.instance.producto)
    serializer.save()


def vta_10_registrar_permuta(*, usuario, **datos):
    """VTA-10 · Registrar una permuta

    Actores: Contador; secundarios: DIAN
    Fase 2 · función permuta
    Tablas: comercial.permuta, compras.documento_soporte, comercial.factura
    Reglas en la base: comercial.aplicar_permuta() (función encendida; no más que el saldo de la factura ni lo
    disponible del documento soporte; crea el pago confirmado de compensación), nucleo.impedir_cambio()
    Endpoints: POST /api/v1/comercial/permutas/ {factura, documento_soporte, valor_compensado, acuerdo}
    Requerimientos: RNF-13

    La base hace todo al insertar; aquí se recalcula la mora (el cliente puede quedar al día, como en VTA-07) y se
    publica comercial.permuta_registrada para la contabilidad (FIN-02). Devuelve la permuta.
    """
    with transaction.atomic():
        permuta = models.Permuta.objects.create(registrado_por_id=usuario.id, **datos)
        with connection.cursor() as cur:
            cur.execute('select comercial.actualizar_mora()')
        publicar('comercial.permuta_registrada', 'comercial.permuta', permuta.id,
                 {'factura_id': permuta.factura_id, 'documento_soporte_id': permuta.documento_soporte_id,
                  'valor': str(permuta.valor_compensado)})
    return permuta


def vta_11_consultar_trazabilidad_lote(*, lote_id, interno=False):
    """VTA-11 · Consultar la trazabilidad de un lote

    Actores: Cliente, Administrador
    Fase 1
    Tablas: comercial.huella_trazabilidad
    Reglas en la base: comercial.v_trazabilidad_lote, comercial.verificar_cadena_huellas()
    Endpoints: GET /api/v1/publico/trazabilidad/{finca}.{lote}/ (sin datos de clientes) y
    GET /api/v1/comercial/trazabilidad/{lote}/ (interno: además el contenido de cada huella y a qué pedidos y clientes llegó)
    Requerimientos: RF-06

    Solo lectura, con la finca ya fijada. La cadena está íntegra si todas las huellas del lote verifican su SHA-256.
    Zona, prácticas e insumos del origen (cosecha, postura) aún no salen: pendiente en el README.
    """
    filas = consultar('select codigo_lote, producto, origen, fecha_produccion, fecha_vencimiento, estado_lote, pedido_id, pedido, '
                      'estado_pedido, cliente_id, cliente, cantidad, estado_reserva '
                      'from comercial.v_trazabilidad_lote where lote_inventario_id = %s order by pedido_id', [lote_id])
    if not filas:
        raise NotFound('El lote no existe')
    # shortcut: verifica toda la cadena de la finca en cada consulta; si crece mucho, guardar la última verificación
    huellas = consultar('select h.hecho, h.contenido::text as contenido, v.valida from comercial.verificar_cadena_huellas() v '
                        'join comercial.huella_trazabilidad h on h.id = v.huella_id where h.lote_inventario_id = %s order by h.id',
                        [lote_id])
    lote = {k: filas[0][k] for k in ('codigo_lote', 'producto', 'origen', 'fecha_produccion', 'fecha_vencimiento', 'estado_lote')}
    respuesta = {'lote': lote, 'cadena_integra': all(h['valida'] for h in huellas),
                 'hechos': [h['hecho'] for h in huellas]}
    if interno:
        respuesta['hechos'] = [{'hecho': h['hecho'], 'contenido': json.loads(h['contenido']), 'valida': h['valida']} for h in huellas]
        respuesta['destinos'] = [{k: f[k] for k in ('pedido_id', 'pedido', 'estado_pedido', 'cliente_id', 'cliente', 'cantidad',
                                                    'estado_reserva')} for f in filas if f['pedido_id']]
    return respuesta


def vta_12_retirar_lote_mercado(*, usuario, lote_inventario, motivo):
    """VTA-12 · Retirar un lote del mercado

    Actores: Administrador; secundarios: Correo y SMS, Canales de mensajería
    Fase 1
    Tablas: comercial.retiro_lote, comercial.retiro_aviso, inventario.bloqueo_lote
    Reglas en la base: comercial.abrir_retiro() (bloquea el lote, crea un aviso por cliente que lo recibió despachado,
    registra la huella y publica lote.retirado)
    Endpoints: POST /api/v1/comercial/retiros-lote/; PATCH /api/v1/comercial/retiros-lote/{id}/avisos/{aviso}/;
    POST /api/v1/comercial/retiros-lote/{id}/cerrar/
    Requerimientos: RF-06, RQ-27

    Paso 3: un evento comercial.aviso_retiro por cliente (mensaje de servicio, no de mercadeo) para el canal del cliente.
    Devuelve el retiro abierto.
    """
    # shortcut: el envío por correo o WhatsApp lo hará quien escuche comercial.aviso_retiro (integración pendiente);
    # mientras tanto el vendedor avisa y lo registra a mano (3a). Marcar avisado_en desde el canal cuando exista.
    with transaction.atomic():
        if models.RetiroLote.objects.filter(lote_inventario=lote_inventario).exclude(estado='cerrado').exists():
            raise ValidationError({'lote_inventario': f'El lote {lote_inventario.codigo_lote} ya tiene un retiro abierto'})
        with connection.cursor() as cur:
            cur.execute('select comercial.abrir_retiro(%s, %s)', [lote_inventario.id, motivo])
            retiro = models.RetiroLote.objects.get(pk=cur.fetchone()[0])
        for aviso in models.RetiroAviso.objects.filter(retiro_lote=retiro):
            publicar('comercial.aviso_retiro', 'comercial.retiro_aviso', aviso.id,
                     {'cliente_id': aviso.cliente_id, 'pedido_id': aviso.pedido_id, 'cantidad': aviso.cantidad,
                      'lote': lote_inventario.codigo_lote, 'motivo': motivo, 'tipo_mensaje': 'servicio'})
    return retiro


def registrar_aviso_retiro(*, usuario, aviso, **datos):
    """VTA-12 3a y 4 · Registra cómo se avisó al cliente (medio_aviso; avisado_en es ahora si no llega) y cuánto
    devolvió. Con todos avisados el retiro pasa a clientes_avisados. Un retiro cerrado no cambia. Devuelve el aviso."""
    with transaction.atomic():
        retiro = models.RetiroLote.objects.select_for_update().get(pk=aviso.retiro_lote_id)
        if retiro.estado == 'cerrado':
            raise ValidationError({'estado': 'El retiro ya está cerrado'})
        for campo, valor in datos.items():
            setattr(aviso, campo, valor)
        if not 0 <= aviso.cantidad_devuelta <= aviso.cantidad:
            raise ValidationError({'cantidad_devuelta': f'Debe estar entre 0 y lo recibido ({aviso.cantidad})'})
        if aviso.medio_aviso and not aviso.avisado_en:
            aviso.avisado_en = timezone.now()
        aviso.save()
        if retiro.estado == 'abierto' and not models.RetiroAviso.objects.filter(retiro_lote=retiro, avisado_en__isnull=True).exists():
            retiro.estado = 'clientes_avisados'
            retiro.save(update_fields=['estado'])
    return aviso


def cerrar_retiro(*, usuario, retiro_id):
    """VTA-12 paso 4 · Cierra el retiro cuando ya se avisó a todos; publica comercial.retiro_cerrado con lo recibido y
    lo devuelto. El bloqueo del lote sigue: su destino (liberar o descartar) se decide en inventario. Devuelve el retiro."""
    with transaction.atomic():
        retiro = models.RetiroLote.objects.select_for_update().filter(pk=retiro_id).first()
        if not retiro:
            raise NotFound(f'No hay retiro {retiro_id}')
        if retiro.estado == 'cerrado':
            raise ValidationError({'estado': 'El retiro ya está cerrado'})
        avisos = models.RetiroAviso.objects.filter(retiro_lote=retiro)
        faltan = avisos.filter(avisado_en__isnull=True).count()
        if faltan:
            raise ValidationError({'estado': f'Faltan {faltan} clientes por avisar'})
        retiro.estado, retiro.cerrado_en = 'cerrado', timezone.now()
        retiro.save(update_fields=['estado', 'cerrado_en'])
        publicar('comercial.retiro_cerrado', 'comercial.retiro_lote', retiro.id,
                 {'lote_id': retiro.lote_inventario_id, 'recibido': sum(a.cantidad for a in avisos),
                  'devuelto': sum(a.cantidad_devuelta for a in avisos)})
    return retiro
