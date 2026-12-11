"""Casos de uso del esquema compras: una función por caso de uso.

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

import logging

from django.db import connection, transaction
from rest_framework.exceptions import ValidationError

from guayacan.db import consultar
from guayacan.eventos import publicar
from guayacan.facturador import facturador

from . import models

log = logging.getLogger(__name__)


def cmp_01_registrar_cotizaciones_precios_mercado(*, usuario, producto=None):
    """CMP-01 · Registrar cotizaciones y precios de mercado

    Actores: Administrador; secundarios: Analista de mercados (IA), Fuentes de mercado
    Fase 1
    Tablas: compras.cotizacion_proveedor, compras.precio_mercado
    Reglas en la base: compras.validar_precio_referencia() (proveedor o nombre, precio positivo, vigencia; lo de la web o
    de un agente lleva el enlace de su fuente: 2a no inventa precios), compras.v_comparacion_precios; migración 037
    Endpoints: CRUD /api/v1/compras/cotizaciones-proveedor/ y /precios-mercado/ (pasos 1 y 2, escribir exige
    compras.registrar_precios); GET /api/v1/compras/comparacion-precios/?producto=
    Requerimientos: RQ-23

    Paso 3: la comparación por producto (mejor cotización vigente frente al último precio de mercado).
    """
    return consultar('select * from compras.v_comparacion_precios where %s::bigint is null or producto_id = %s order by producto',
                     [producto, producto])


def cmp_02_crear_aprobar_orden_compra(*, usuario, orden):
    """CMP-02 · Crear y aprobar una orden de compra

    Actores: Administrador; secundarios: Analista de mercados (IA)
    Fase 1
    Tablas: compras.orden_compra, compras.orden_compra_detalle
    Reglas en la base: compras.preparar_orden() (nace en borrador con consecutivo OC-AAAA-n), compras.proteger_orden()
    (solo una persona aprueba o anula, con líneas; anular lleva motivo), compras.aprobar_orden() (solo un borrador),
    compras.proteger_linea_orden() (líneas solo en borrador), compras.totalizar_orden(); migración 038
    Endpoints: CRUD /api/v1/compras/ordenes-compra/ y /ordenes-compra/{id}/lineas/ (paso 1, compras.crear_orden);
    POST /ordenes-compra/{id}/aprobar/ (paso 2) y /anular/ {motivo} (2a), compras.aprobar_orden
    Requerimientos: RQ-23

    Paso 2: aprueba la orden. Paso 3: publica compras.orden_aprobada para quien la envía al proveedor por correo o
    WhatsApp. Devuelve la orden.
    """
    with transaction.atomic():
        with connection.cursor() as cur:
            cur.execute('select compras.aprobar_orden(%s)', [orden.id])
        orden.refresh_from_db()
        publicar('compras.orden_aprobada', 'compras.orden_compra', orden.id,
                 {'numero': orden.numero, 'proveedor_id': orden.proveedor_id, 'total': str(orden.total)})
    return orden


def anular_orden(*, orden, motivo):
    """CMP-02 2a (y CMP-03 1a, el saldo que ya no llegará): anula la orden con su motivo. Devuelve la orden."""
    with transaction.atomic():
        orden.estado, orden.motivo_anulacion = 'anulada', motivo
        orden.save(update_fields=['estado', 'motivo_anulacion'])
    orden.refresh_from_db()
    return orden


def cmp_03_recibir_compra_bodega(*, usuario, orden, lineas):
    """CMP-03 · Recibir una compra en bodega

    Actores: Operario de campo
    Fase 1
    Tablas: compras.orden_compra, inventario.lote_inventario
    Reglas en la base: compras.recibir_linea() (orden aprobada o parcial; no más de lo pedido; crea el lote con el costo
    pactado y INV-02 hace código, vencimiento, kardex y etiqueta), compras.rechazar_linea() (1b con observación),
    compras.estado_recepcion() (1a parcial o recibida); migración 039
    Endpoints: POST /api/v1/compras/ordenes-compra/{id}/recibir/ {lineas: [{linea, cantidad, bodega, fecha_produccion}
    o {linea, rechazar: true, observacion}]}
    Requerimientos: RF-06

    Todo o nada. Publica compras.compra_recibida con el valor recibido para el anticipo (FIN-11) y la contabilidad.
    Devuelve (orden, ids de los lotes creados). Una línea de otra orden: 400.
    """
    propias = dict(models.OrdenCompraDetalle.objects.filter(orden_compra=orden).values_list('id', 'precio_unitario'))
    if ajenas := [d['linea'] for d in lineas if d['linea'] not in propias]:
        raise ValidationError({'lineas': f'No son de la orden {orden.numero}: {ajenas}'})
    lotes, valor = [], 0
    with transaction.atomic(), connection.cursor() as cur:
        for d in lineas:
            if d['rechazar']:
                cur.execute('select compras.rechazar_linea(%s, %s)', [d['linea'], d.get('observacion')])
                continue
            cur.execute('select compras.recibir_linea(%s, %s, %s, %s)', [d['linea'], d['cantidad'], d['bodega'].id, d.get('fecha_produccion')])
            lotes.append(cur.fetchone()[0])
            valor += d['cantidad'] * propias[d['linea']]
        orden.refresh_from_db()
        publicar('compras.compra_recibida', 'compras.orden_compra', orden.id,
                 {'numero': orden.numero, 'proveedor_id': orden.proveedor_id, 'valor': f'{valor:.2f}', 'estado': orden.estado, 'lotes': lotes})
    return orden, lotes


def cmp_04_emitir_documento_soporte_electronico(*, usuario, documento):
    """CMP-04 · Emitir un documento soporte electrónico

    Actores: Contador; secundarios: DIAN
    Fase 1
    Tablas: compras.documento_soporte
    Reglas en la base: compras.preparar_documento_soporte() (regla fija, no la IA; consecutivo DS-n; aceptado no cambia;
    mismo proveedor de la orden); migración 040
    Endpoints: CRUD /api/v1/compras/documentos-soporte/ (paso 1) y POST /documentos-soporte/{id}/transmitir/ (pasos 2 y 3),
    permiso compras.emitir_documento_soporte
    Requerimientos: RNF-13

    Envía el documento al proveedor tecnológico (guayacan/facturador.py). Aceptado: guarda CUDS y XML y publica
    compras.documento_soporte_aceptado (FIN-02 lo contabiliza). 2a rechazado: guarda el motivo para corregir y reenviar.
    Si el proveedor no responde queda pendiente. Devuelve el documento.
    """
    with transaction.atomic():
        documento = models.DocumentoSoporte.objects.select_for_update().get(pk=documento.pk)
        documento.estado_dian, documento.motivo_rechazo = 'pendiente', None  # aceptado: la base lo rechaza (422)
        documento.save(update_fields=['estado_dian', 'motivo_rechazo'])
    try:
        respuesta = facturador().emitir_soporte(documento)
    except Exception:  # noqa: BLE001  proveedor caído: queda pendiente y se reenvía
        log.exception('No se pudo enviar a la DIAN el documento soporte %s-%s', documento.prefijo, documento.numero)
        return documento
    with transaction.atomic():
        if respuesta['estado'] == 'aceptado':
            documento.estado_dian, documento.cuds, documento.xml_url = 'aceptado', respuesta['cuds'], respuesta['xml_url']
            documento.save(update_fields=['estado_dian', 'cuds', 'xml_url'])
            publicar('compras.documento_soporte_aceptado', 'compras.documento_soporte', documento.id,
                     {'proveedor_id': documento.proveedor_id, 'total': str(documento.total), 'cuds': documento.cuds})
        else:
            documento.estado_dian, documento.motivo_rechazo = 'rechazado', respuesta['motivo']
            documento.save(update_fields=['estado_dian', 'motivo_rechazo'])
    documento.refresh_from_db()
    return documento
