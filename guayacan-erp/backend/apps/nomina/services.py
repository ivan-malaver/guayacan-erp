"""Casos de uso del esquema nomina: una función por caso de uso.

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

import csv
import io
import logging
from decimal import Decimal

import openpyxl
from django.db import connection, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone

from guayacan.eventos import publicar
from guayacan.facturador import facturador

from . import models

log = logging.getLogger(__name__)


def nom_02_preparar_prenomina(*, usuario, periodo):
    """NOM-02 · Preparar la prenómina

    Actores: Contador, Encargado de finca
    Fase 1
    Tablas: nomina.periodo_nomina, nomina.novedad
    Reglas en la base: nomina.preparar_prenomina() (salario de los contratos, 2b proporcional, auxilio hasta 2 SMMLV,
    jornales y destajo de tareas aprobadas, 2a una vez por tarea, jornadas aprobadas), nomina.validar_novedad()
    Endpoints: POST /api/v1/nomina/periodos/{id}/prenomina/ (CRUD de periodos en /periodos-nomina/)
    Requerimientos: RF-17

    Se puede correr otra vez: solo agrega lo que falta. Publica nomina.prenomina_preparada para que el encargado la revise
    (paso 3). Devuelve (periodo, novedades agregadas).
    """
    with transaction.atomic(), connection.cursor() as cur:
        cur.execute('select nomina.preparar_prenomina(%s)', [periodo.id])
        nuevas = cur.fetchone()[0]
        periodo.refresh_from_db()
        publicar('nomina.prenomina_preparada', 'nomina.periodo_nomina', periodo.id, {'codigo': periodo.codigo, 'novedades': nuevas})
    return periodo, nuevas


def nom_04_liquidar_nomina(*, usuario, periodo):
    """NOM-04 · Liquidar la nómina

    Actores: Contador
    Fase 1
    Tablas: nomina.liquidacion, nomina.liquidacion_detalle, nomina.provision_prestacion
    Reglas en la base: nomina.liquidar() (devengado, aportes del trabajador, neto y provisiones de contrato con tarifas de
    parámetros; 1a reemplaza la anterior), nomina.causar() (comprobante de causación en borrador); migración 047
    Endpoints: POST /api/v1/nomina/periodos/{id}/liquidar/
    Requerimientos: RF-17

    Paso 4: el desprendible de cada trabajador está en /liquidaciones/ y /liquidaciones/{id}/detalles/. El contador
    contabiliza la causación (FIN-02) antes de cerrar (NOM-05). Publica nomina.liquidada. Devuelve el periodo con el
    número de liquidaciones.
    """
    with transaction.atomic(), connection.cursor() as cur:
        cur.execute('select nomina.liquidar(%s)', [periodo.id])
        liquidaciones = cur.fetchone()[0]
        cur.execute('select nomina.causar(%s)', [periodo.id])
        periodo.refresh_from_db()
        publicar('nomina.liquidada', 'nomina.periodo_nomina', periodo.id,
                 {'codigo': periodo.codigo, 'liquidaciones': liquidaciones, 'comprobante_id': periodo.comprobante_id})
    return periodo, liquidaciones


def nom_05_cerrar_periodo_nomina(*, usuario, periodo):
    """NOM-05 · Cerrar el periodo de nómina

    Actores: Familia, Contador
    Fase 2
    Tablas: nomina.periodo_nomina, finanzas.comprobante
    Reglas en la base: nomina.cerrar() (cierra quien llama, aprueba quien contabilizó la causación; 2b sin causación
    contabilizada), nomina.proteger_periodo() (2a dos personas distintas, 2c ningún agente, aprueba las liquidaciones);
    migraciones 048 y 049
    Endpoints: POST /api/v1/nomina/periodos/{id}/cerrar/
    Requerimientos: RQ-29

    Publica nomina.periodo_cerrado para los pagos (NOM-06). Devuelve el periodo.
    """
    with transaction.atomic(), connection.cursor() as cur:
        cur.execute('select nomina.cerrar(%s)', [periodo.id])
        periodo.refresh_from_db()
        publicar('nomina.periodo_cerrado', 'nomina.periodo_nomina', periodo.id,
                 {'codigo': periodo.codigo, 'comprobante_id': periodo.comprobante_id})
    return periodo


def nom_06_aprobar_pago(*, usuario, pago_id, segunda=False):
    """NOM-06 · Preparar y aprobar los pagos de nómina: primera aprobación (familia) o segunda (encargado)

    Actores: Contador, Familia (y el encargado para la segunda aprobación)
    Fase 2
    Tablas: nomina.pago_nomina
    Reglas en la base: nomina.validar_pago() (1a no supera el neto, 2a quien prepara no aprueba, nadie aprueba su propio
    pago, la segunda es de una tercera persona y va después de la primera, el pago aprobado no cambia; migración 050),
    nomina.firmar_pago() (firma quien llama, una sola vez cada firma: repetir da 422; migración 051)
    Endpoints: CRUD /api/v1/nomina/pagos-nomina/ (prepara el contador), POST /pagos-nomina/{id}/aprobar/ y
    POST /pagos-nomina/{id}/segunda-aprobacion/
    Requerimientos: RQ-29

    Devuelve el pago.
    """
    with transaction.atomic(), connection.cursor() as cur:
        pago = get_object_or_404(models.PagoNomina, pk=pago_id)
        cur.execute('select nomina.firmar_pago(%s, %s)', [pago.id, segunda])  # firmar dos veces: 422
        pago.refresh_from_db()
    return pago


def nom_06_registrar_pago(*, usuario, pago_id, referencia):
    """NOM-06 paso 4: el contador registra la transferencia hecha con su referencia. La base exige la aprobación y, sobre
    monto_doble_aprobacion, la segunda (4a); con el neto pagado, nomina.marcar_pagada() deja la liquidación pagada.
    Publica nomina.pago_registrado. Devuelve el pago."""
    with transaction.atomic():
        pago = get_object_or_404(models.PagoNomina.objects.select_for_update(), pk=pago_id)
        pago.pagado_en, pago.referencia = timezone.now(), referencia
        pago.save(update_fields=['pagado_en', 'referencia'])
        pago.refresh_from_db()
        publicar('nomina.pago_registrado', 'nomina.pago_nomina', pago.id,
                 {'liquidacion_id': pago.liquidacion_id, 'valor': str(pago.valor), 'medio': pago.medio, 'referencia': referencia})
    return pago


def nom_07_generar_pila_exportar_contador(*, usuario, periodo, formato, ruta):
    """NOM-07 · Generar la PILA y exportar al contador

    Actores: Contador
    Fase 2
    Tablas: nomina.planilla_pila, nomina.exportacion_nomina
    Reglas en la base: nomina.registrar_descarga() (solo el periodo cerrado; cada descarga queda registrada con quién la
    hizo; nunca un agente), nomina.aportes() (aportes del trabajador y del empleador con tarifas de parámetros); migración 052
    Endpoints: GET /api/v1/nomina/periodos/{id}/pila/; GET /api/v1/nomina/periodos/{id}/exportar/?formato=csv|excel
    Requerimientos: RQ-29

    formato: 'pila' (resumen de aportes en CSV; decisión del usuario: el TXT de la Resolución 2388 queda pendiente), 'csv'
    o 'excel' (líneas de la liquidación por trabajador y concepto). Devuelve (nombre del archivo, tipo de contenido, bytes).
    """
    with transaction.atomic(), connection.cursor() as cur:
        cur.execute('select nomina.registrar_descarga(%s, %s, %s)', [periodo.id, formato, ruta])
        if formato == 'pila':
            cur.execute('select tipo_documento, numero_documento, trabajador, dias, ibc, salud_trabajador, pension_trabajador, '
                        'salud_empleador, pension_empleador, arl, caja, sena, icbf, total from nomina.aportes(%s)', [periodo.id])
        else:
            cur.execute("select t.tipo_documento, t.numero_documento, trim(coalesce(t.nombres, '') || ' ' || coalesce(t.apellidos, '')) "
                        'trabajador, c.codigo concepto, c.nombre, c.tipo, d.cantidad, d.valor from nomina.liquidacion l '
                        'join terceros.empleado e on e.id = l.empleado_id join terceros.tercero t on t.id = e.tercero_id '
                        'join nomina.liquidacion_detalle d on d.liquidacion_id = l.id '
                        'join nomina.concepto_nomina c on c.id = d.concepto_id '
                        'where l.periodo_id = %s order by trabajador, c.tipo, c.codigo', [periodo.id])
        encabezado, filas = [col.name for col in cur.description], cur.fetchall()
    if formato == 'excel':
        libro = openpyxl.Workbook()
        hoja = libro.active
        hoja.append(encabezado)
        for fila in filas:
            hoja.append(list(fila))
        salida = io.BytesIO()
        libro.save(salida)
        return f'nomina_{periodo.codigo}.xlsx', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', salida.getvalue()
    # CSV para Excel en Colombia: UTF-8 con BOM, «;» entre columnas y coma decimal
    texto = io.StringIO()
    escritor = csv.writer(texto, delimiter=';', lineterminator='\r\n')
    escritor.writerow(encabezado)
    escritor.writerows([str(v).replace('.', ',') if isinstance(v, Decimal) else v for v in fila] for fila in filas)
    nombre = f'PILA_{periodo.codigo}.csv' if formato == 'pila' else f'nomina_{periodo.codigo}.csv'
    return nombre, 'text/csv; charset=utf-8', texto.getvalue().encode('utf-8-sig')


def nom_08_transmitir_nomina_electronica(*, usuario, periodo):
    """NOM-08 · Transmitir la nómina electrónica

    Actores: Contador; secundarios: DIAN
    Fase 2 · función nomina_electronica
    Tablas: nomina.documento_nomina_electronica
    Reglas en la base: nomina.validar_documento_electronico() (función encendida, régimen definido, una persona, solo
    liquidaciones pagadas, un documento vigente por liquidación; lo que la DIAN aceptó o rechazó no cambia),
    nomina.preparar_documentos(); migración 053
    Endpoints: POST /api/v1/nomina/periodos/{id}/transmitir/
    Requerimientos: RQ-29

    Crea los documentos que faltan (2a: de ajuste si la DIAN rechazó el anterior) y envía los pendientes del periodo al
    proveedor, como VTA-06. Devuelve los documentos del periodo.
    """
    with transaction.atomic(), connection.cursor() as cur:
        cur.execute('select nomina.preparar_documentos(%s)', [periodo.id])
    del_periodo = models.DocumentoNominaElectronica.objects.filter(liquidacion__periodo=periodo)
    for documento_id in del_periodo.filter(estado='pendiente').values_list('id', flat=True):
        enviar_documento_nomina(documento_id=documento_id)
    return del_periodo.order_by('liquidacion_id', 'id')


def enviar_documento_nomina(*, documento_id):
    """NOM-08 pasos 2 y 3 · Envía un documento pendiente al proveedor tecnológico y guarda CUNE, XML y respuesta. Si el
    proveedor no responde, queda pendiente y la tarea programada lo reenvía. Devuelve el documento."""
    with transaction.atomic():
        documento = models.DocumentoNominaElectronica.objects.select_for_update().get(pk=documento_id)
        if documento.estado != 'pendiente':
            return documento
        try:
            respuesta = facturador().emitir_nomina(documento)
        except Exception:  # noqa: BLE001  proveedor caído: se reintenta en la próxima pasada de la tarea
            log.exception('No se pudo enviar a la DIAN el documento de nómina %s', documento.id)
            return documento
        documento.estado, documento.respuesta, documento.enviado_en = respuesta['estado'], respuesta, timezone.now()
        documento.cune, documento.xml_url = respuesta.get('cune'), respuesta.get('xml_url')
        documento.save(update_fields=['estado', 'respuesta', 'enviado_en', 'cune', 'xml_url'])
    return documento


def transmitir_pendientes():
    """NOM-08 · Lo que hace la tarea programada en una finca: reenvía los documentos de nómina que quedaron pendientes."""
    for documento_id in models.DocumentoNominaElectronica.objects.filter(estado='pendiente').values_list('id', flat=True):
        enviar_documento_nomina(documento_id=documento_id)
