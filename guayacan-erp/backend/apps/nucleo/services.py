"""Casos de uso del esquema nucleo: una función por caso de uso.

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
import json

from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import PermissionDenied, ValidationError

from guayacan.captura import TABLAS_CAPTURA
from guayacan.db import consultar
from guayacan.eventos import publicar  # noqa: F401
from guayacan.permisos import tiene_permiso
from guayacan.sincronizacion import _modelo_y_serializer, _permiso_escritura, insertar_idempotente

from . import models
from .usuario import Usuario


def nuc_01_zonas_geojson():
    """NUC-01 paso 5 · Las zonas de la finca como GeoJSON en WGS84 (EPSG 4326), que es lo que pinta el mapa.

    Configurar la finca y sus zonas es el CRUD (nucleo.configurar_finca). La base guarda en CTM12 (EPSG 9377) y
    nucleo.validar_zona() rechaza polígonos inválidos (4); 4a código repetido 409; 4b otra finca, RLS. 2a: la zona sin
    polígono sale con geometry null y sin_geometria = true para dibujarla después.
    """
    filas = consultar('select id, codigo, nombre, tipo_zona, activa, st_asgeojson(st_transform(geometria, 4326)) as geometria '
                      'from nucleo.zona order by codigo')
    return {'type': 'FeatureCollection', 'features': [
        {'type': 'Feature', 'id': f['id'], 'geometry': json.loads(f['geometria']) if f['geometria'] else None,
         'properties': {'codigo': f['codigo'], 'nombre': f['nombre'], 'tipo_zona': f['tipo_zona'], 'activa': f['activa'],
                        'sin_geometria': f['geometria'] is None}} for f in filas]}


def nuc_02_crear_usuario(**datos):
    """NUC-02 paso 1 · Crea el usuario sin contraseña usable (la fija él con el enlace de SEG-02). 1a: si el correo ya existe
    se devuelve ese usuario sin tocarlo y solo se le asigna el rol en esta finca (POST /usuarios/{id}/roles/).

    Devuelve (usuario, nuevo). Asignar roles y permisos es el CRUD anidado (nucleo.gestionar_usuarios); 3a y 3b:
    seguridad.vigilar_privilegios() alerta al dar administrador o contador y al cambiar permisos de un rol.
    """
    with transaction.atomic():
        existente = Usuario.objects.filter(correo__iexact=datos['correo']).first()
        if existente:
            return existente, False
        return Usuario.objects.create_user(password=None, **datos), True


def nuc_03_registrar_parametro(**datos):
    """NUC-03 pasos 3 y 4 · Registra el valor nuevo de un parámetro para esta finca (3a: el nacional sigue para las demás);
    nucleo.cerrar_vigencia_parametro() cierra el anterior el día previo. Devuelve (parámetro, advertencia).

    3b: si rige desde una fecha con periodos de nómina o contabilidad ya cerrados, se advierte que no se recalculan.
    """
    with transaction.atomic():
        predio = consultar('select nucleo.predio_actual() as predio')[0]['predio']
        parametro = models.Parametro.objects.create(predio_id=predio, **datos)
        parametro.refresh_from_db()
        cerrados = consultar("select exists (select 1 from nomina.periodo_nomina where estado = 'cerrado' and hasta >= %s) "
                             "or exists (select 1 from finanzas.periodo_contable where estado = 'cerrado' "
                             "and make_date(anio, mes, 1) + interval '1 month' > %s) as hay", [parametro.vigente_desde] * 2)[0]['hay']
    advertencia = 'Hay periodos de nómina o contabilidad cerrados desde esa fecha: sus cierres no se recalculan' if cerrados else None
    return parametro, advertencia


def nuc_07_resolver_nota_voz(*, usuario, nota_id, confirmar, valores=None):
    """NUC-07 · El operario confirma (tal cual o corregida) o descarta la nota que interpretó el orquestador.

    Actores: Operario de campo; secundarios: Orquestador (IA) · Fase 2 · función notas_voz
    La interpretación llega como {"tabla": "produccion.registro_postura", "valores": {...}} (PATCH del servicio de agentes).
    Reglas en la base: nucleo.preparar_nota_voz() (solo se confirma una nota interpretada, solo quien la grabó y nunca un
    agente; confirmar exige el registro: 3a sin propuesta se registra a mano; lo resuelto no vuelve atrás: 422).
    Paso 5: el registro se crea como en NUC-05 (tabla de captura, permiso de su vista, su serializer y el id_cliente de la
    nota). 5a: si una regla de la tabla destino lo rechaza, no se guarda nada y la nota sigue interpretada.
    """
    with transaction.atomic():
        nota = get_object_or_404(models.NotaVoz.objects.select_for_update(), pk=nota_id)
        if confirmar:
            propuesta = dict(nota.interpretacion or {})
            if valores is not None:
                propuesta['valores'] = valores  # paso 4: el operario corrige lo interpretado
                nota.interpretacion = propuesta
            if propuesta.get('tabla'):
                nota.registro_tabla = propuesta['tabla']
                nota.registro_id = _crear_registro_de_nota(usuario, nota, propuesta['tabla'], propuesta.get('valores') or {})
        nota.estado = 'confirmada' if confirmar else 'descartada'
        nota.save(update_fields=['estado', 'interpretacion', 'registro_tabla', 'registro_id'])
        nota.refresh_from_db()
    return nota


def _crear_registro_de_nota(usuario, nota, tabla, valores):
    """NUC-07 paso 5: inserta el registro propuesto con las mismas barreras que la sincronización sin conexión."""
    if tabla not in TABLAS_CAPTURA or tabla == 'nucleo.nota_voz':
        raise ValidationError({'tabla': f'Una nota de voz no crea registros en {tabla}'})
    modelo, clase_serializer = _modelo_y_serializer(tabla)
    permiso = _permiso_escritura(modelo)
    if permiso and not tiene_permiso(usuario.pk, permiso):
        raise PermissionDenied(f'Necesita el permiso {permiso}')
    datos = clase_serializer(data=valores)
    datos.is_valid(raise_exception=True)
    nuevo = insertar_idempotente(modelo, datos.validated_data, nota.id_cliente, nota.capturado_en)
    # Reintentar la confirmación no duplica: el registro ya existe con el id_cliente de la nota
    return nuevo or modelo.objects.get(id_cliente=nota.id_cliente).pk


def nuc_08_practicar_finca_aprendizaje(*, usuario, **datos):
    """NUC-08 · Practicar en la finca de aprendizaje

    Actores: Estudiante, Instructor
    Fase 1 · función modo_aprendiz
    Tablas: nucleo.predio, nucleo.funcionalidad
    Reglas en la base: nucleo.predios_del_usuario()
    Endpoints: CRUD de sus tablas
    Requerimientos: RNF-11

    Parámetros: usuario (quien hace la petición) y **datos (lo que validó el serializer).
    """
    # Por construir. Pasos sugeridos para NUC-08:
    # 1. with transaction.atomic():
    # 2. La función «modo_aprendiz» debe estar encendida en la finca (la base lo exige con nucleo.exigir_funcion)
    # 3. Llamar a la base: nucleo.predios_del_usuario()
    # 4. publicar('nucleo.<hecho>', '<esquema.tabla>', id, {...}) si otros módulos deben enterarse
    # 5. Devolver el resultado para la respuesta
    raise NotImplementedError('NUC-08: por construir')


def nuc_10_administrar_llaves_api_b2b_webhooks(*, usuario, **datos):
    """NUC-10 · Administrar llaves de API B2B y webhooks

    Actores: Administrador; secundarios: Sistema del cliente B2B
    Fase 3 · función api_b2b
    Tablas: nucleo.llave_api, nucleo.webhook_suscripcion, nucleo.webhook_entrega
    Reglas en la base: nucleo.validar_llave_api(), nucleo.autenticar_llave_api(), nucleo.validar_webhook()
    Endpoints: GET /api/b2b/v1/catalogo/; POST /api/b2b/v1/pedidos/
    Requerimientos: RQ-43

    Parámetros: usuario (quien hace la petición) y **datos (lo que validó el serializer).
    """
    # Por construir. Pasos sugeridos para NUC-10:
    # 1. with transaction.atomic():
    # 2. La función «api_b2b» debe estar encendida en la finca (la base lo exige con nucleo.exigir_funcion)
    # 3. Llamar a la base: nucleo.validar_llave_api(), nucleo.autenticar_llave_api(), nucleo.validar_webhook()
    # 4. publicar('nucleo.<hecho>', '<esquema.tabla>', id, {...}) si otros módulos deben enterarse
    # 5. Devolver el resultado para la respuesta
    raise NotImplementedError('NUC-10: por construir')
