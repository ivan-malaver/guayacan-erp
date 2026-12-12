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

from django.db import connection, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone

from guayacan.eventos import publicar

from . import models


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


def nom_07_generar_pila_exportar_contador(*, usuario, **datos):
    """NOM-07 · Generar la PILA y exportar al contador

    Actores: Contador
    Fase 2
    Tablas: nomina.planilla_pila, nomina.exportacion_nomina
    Reglas en la base: formato y permisos de DRF
    Endpoints: GET /api/v1/nomina/periodos/{id}/pila/; GET /api/v1/nomina/periodos/{id}/exportar/?formato=
    Requerimientos: RQ-29

    Parámetros: usuario (quien hace la petición) y **datos (lo que validó el serializer).
    """
    # Por construir. Pasos sugeridos para NOM-07:
    # 1. with transaction.atomic():
    # 3. Guardar con el serializer (el CRUD ya lo hace) o con models.<Clase>.objects.create(...)
    # 4. publicar('nomina.<hecho>', '<esquema.tabla>', id, {...}) si otros módulos deben enterarse
    # 5. Devolver el resultado para la respuesta
    raise NotImplementedError('NOM-07: por construir')


def nom_08_transmitir_nomina_electronica(*, usuario, **datos):
    """NOM-08 · Transmitir la nómina electrónica

    Actores: Contador; secundarios: DIAN
    Fase 2 · función nomina_electronica
    Tablas: nomina.documento_nomina_electronica
    Reglas en la base: nomina.validar_documento_electronico()
    Endpoints: CRUD de sus tablas
    Requerimientos: RQ-29

    Parámetros: usuario (quien hace la petición) y **datos (lo que validó el serializer).
    """
    # Por construir. Pasos sugeridos para NOM-08:
    # 1. with transaction.atomic():
    # 2. La función «nomina_electronica» debe estar encendida en la finca (la base lo exige con nucleo.exigir_funcion)
    # 3. Llamar a la base: nomina.validar_documento_electronico()
    # 4. publicar('nomina.<hecho>', '<esquema.tabla>', id, {...}) si otros módulos deben enterarse
    # 5. Devolver el resultado para la respuesta
    raise NotImplementedError('NOM-08: por construir')
