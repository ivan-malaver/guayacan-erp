"""Casos de uso del esquema documental: una función por caso de uso.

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
from django.db import transaction
from django.shortcuts import get_object_or_404

from guayacan.db import consultar
from guayacan.eventos import publicar

from . import models


def doc_01_cambiar_estado(*, documento_id, version_id, estado):
    """DOC-01 pasos 3 y 4 · Envía la versión a revisión o la aprueba.

    Actores: Encargado de finca, Administrador · Fase 1 · Tablas: documental.documento, documental.version_documento
    Reglas en la base: documental.validar_version() (borrador -> en revisión -> aprobada; la aprueba una persona distinta de
    quien la envió; una aprobada no cambia su archivo, 3a) y documental.obsoletar_anteriores() (paso 4).
    Crear el documento y subir la versión es el CRUD (documental.gestionar); 1a: con datos personales la base exige
    finalidad y conservar_hasta. Al aprobar avisa con documental.version_aprobada (la base de conocimiento la reindexa).
    """
    with transaction.atomic():
        version = get_object_or_404(models.VersionDocumento.objects.select_for_update(), pk=version_id, documento_id=documento_id)
        version.estado = estado
        version.save(update_fields=['estado'])
        version.refresh_from_db()
        if estado == 'aprobada':
            publicar('documental.version_aprobada', 'documental.version_documento', version.id,
                     {'documento_id': documento_id, 'version': version.version})
    return version


def doc_02_vigentes(*, agente=False, q=None, situacion=None, uso_agentes=None):
    """DOC-02 y DOC-03 · La versión aprobada de cada documento (documental.v_vigentes) con los días para vencer.

    q busca en código, título o tipo; situacion filtra vigente, por_vencer o vencido. Los avisos a 30, 15 y 1 día los
    publica cada noche documental.avisar_vencimientos() (config/celery.py). DOC-03 1a: un agente solo ve lo autorizado para
    agentes y no vencido, como documental.documento_para_agente().
    shortcut: archivo_url es la ruta en MinIO, no un enlace temporal firmado; firmarlo cuando el backend hable con MinIO.
    """
    filtros, parametros = [], []
    if agente:
        uso_agentes = True
        filtros.append("situacion <> 'vencido'")
    if uso_agentes is not None:
        filtros.append('uso_agentes = %s')
        parametros.append(uso_agentes)
    if situacion:
        filtros.append('situacion = %s')
        parametros.append(situacion)
    if q:
        filtros.append('(codigo ilike %s or titulo ilike %s or tipo ilike %s)')
        parametros += [f'%{q}%'] * 3
    donde = ' where ' + ' and '.join(filtros) if filtros else ''
    return consultar('select *, vence_en - current_date as dias_para_vencer from documental.v_vigentes' + donde +
                     ' order by codigo', parametros)
