"""Casos de uso del esquema cumplimiento: una función por caso de uso.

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
from django.db import connection, transaction  # noqa: F401
from django.shortcuts import get_object_or_404

from guayacan.db import consultar
from guayacan.eventos import publicar  # noqa: F401

from . import models


def cum_05_registrar_auditoria_externa_no_conformidades(*, usuario, **datos):
    """CUM-05 · Registrar una auditoría externa y sus no conformidades

    Actores: Administrador; secundarios: Auditor externo
    Fase 2
    Tablas: cumplimiento.auditoria_externa, cumplimiento.no_conformidad
    Reglas en la base: formato y permisos de DRF
    Endpoints: GET /api/v1/cumplimiento/expedientes/{id}/paquete-auditor/
    Requerimientos: RQ-33

    Parámetros: usuario (quien hace la petición) y **datos (lo que validó el serializer).
    """
    # Por construir. Pasos sugeridos para CUM-05:
    # 1. with transaction.atomic():
    # 3. Guardar con el serializer (el CRUD ya lo hace) o con models.<Clase>.objects.create(...)
    # 4. publicar('cumplimiento.<hecho>', '<esquema.tabla>', id, {...}) si otros módulos deben enterarse
    # 5. Devolver el resultado para la respuesta
    raise NotImplementedError('CUM-05: por construir')


def cum_06_ejecutar_verificar_acciones_correctivas(*, usuario, **datos):
    """CUM-06 · Ejecutar y verificar acciones correctivas

    Actores: Encargado de finca, Administrador
    Fase 2
    Tablas: cumplimiento.accion_correctiva, cumplimiento.no_conformidad, personal.tarea
    Reglas en la base: cumplimiento.verificar_accion(), cumplimiento.cerrar_no_conformidad()
    Endpoints: CRUD de sus tablas
    Requerimientos: RQ-33, RQ-28

    Parámetros: usuario (quien hace la petición) y **datos (lo que validó el serializer).
    """
    # Por construir. Pasos sugeridos para CUM-06:
    # 1. with transaction.atomic():
    # 3. Llamar a la base: cumplimiento.verificar_accion(), cumplimiento.cerrar_no_conformidad()
    # 4. publicar('cumplimiento.<hecho>', '<esquema.tabla>', id, {...}) si otros módulos deben enterarse
    # 5. Devolver el resultado para la respuesta
    raise NotImplementedError('CUM-06: por construir')


def cum_03_evaluar_expediente(*, expediente_id):
    """CUM-03 · Evalúa el expediente contra su evidencia (botón Evaluar; la tarea diaria corre la misma función).

    Reglas en la base: cumplimiento.evaluar_expediente() crea las evaluaciones que falten y aplica la regla de cada
    requisito (habilitación, documento vigente o registro reciente; sin regla, las evidencias de CUM-04); 2a: no_aplica no
    se toca. 4a: cumplimiento.avisar_no_cumple() publica cumplimiento.requisito_no_cumple. CUM-01 y CUM-02 son el CRUD
    (cumplimiento.validar_requisito() revisa la regla; cumplimiento.validar_expediente() exige la función de la norma).
    """
    with transaction.atomic():
        expediente = get_object_or_404(models.Expediente, pk=expediente_id)
        with connection.cursor() as cur:
            cur.execute('select cumplimiento.evaluar_expediente(%s)', [expediente.id])
            faltan = cur.fetchone()[0]
    return faltan, models.EvaluacionRequisito.objects.filter(expediente=expediente).order_by('requisito_id')


def cum_07_granja_biosegura():
    """CUM-07 · Situación frente a la Resolución ICA 3651 de 2014 (cumplimiento.v_granja_biosegura). La alerta diaria la
    publica cumplimiento.vigilar_granja_biosegura() (config/celery.py)."""
    return consultar('select * from cumplimiento.v_granja_biosegura')[0]
