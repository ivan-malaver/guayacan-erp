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
import hashlib
import json
import secrets

from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.comercial import services as comercial
from apps.inventario.models import Producto
from apps.terceros.models import Cliente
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


def nuc_10_crear_llave(**datos):
    """NUC-10 pasos 1 y 2 · El administrador crea la llave de un cliente B2B; se entrega completa una sola vez.

    La llave es «gyc_xxxxxxxx.<secreto>»: la base guarda el prefijo (para encontrarla) y la huella SHA-256 de la llave
    completa, nunca la llave. nucleo.validar_llave_api() exige api_b2b encendida, un cliente (1a), alcances permitidos y
    que no esté vencida. Devuelve la fila y la llave en texto.
    """
    prefijo = 'gyc_' + secrets.token_hex(4)
    llave = f'{prefijo}.{secrets.token_urlsafe(32)}'
    with transaction.atomic():
        fila = models.LlaveApi.objects.create(prefijo=prefijo, hash_llave=hashlib.sha256(llave.encode()).hexdigest(), **datos)
        fila.refresh_from_db()
    return fila, llave


def nuc_10_autenticar_llave(llave, ip):
    """NUC-10 paso 3 · nucleo.autenticar_llave_api() reconoce la llave y fija la finca de la llave para la petición.

    Devuelve (tercero_id, alcances) o None: 3a vencida, revocada, inválida o con api_b2b apagada; 3b la llave señuelo
    bloquea la IP y alerta; una IP bloqueada no entra."""
    prefijo = llave.split('.', 1)[0][:12]
    fila = consultar('select nucleo.autenticar_llave_api(%s, %s, %s::inet) as tercero',
                     [prefijo, hashlib.sha256(llave.encode()).hexdigest(), ip])[0]
    if fila['tercero'] is None:
        return None
    return fila['tercero'], list(models.LlaveApi.objects.filter(prefijo=prefijo).values_list('alcances', flat=True).get())


def nuc_10_catalogo(tercero_id):
    """NUC-10 · GET /api/b2b/v1/catalogo/: lo disponible con el precio vigente de la lista del cliente (o PUBLICO)."""
    return consultar('select v.sku, v.nombre, v.descripcion, v.unidad, v.precio_unitario, v.cantidad_disponible, v.proxima_fecha_limite '
                     'from comercial.v_catalogo_disponible v where v.lista = coalesce((select l.codigo from terceros.cliente c '
                     'join comercial.lista_precios l on l.id = c.lista_precios_id where c.tercero_id = %s), %s) order by v.nombre',
                     [tercero_id, 'PUBLICO'])


def nuc_10_crear_pedido(tercero_id, *, lineas, **datos):
    """NUC-10 paso 4 · El pedido del sistema del cliente entra en borrador (VTA-03) para que un vendedor lo confirme."""
    with transaction.atomic():
        cliente = Cliente.objects.get(tercero_id=tercero_id)
        pedido = comercial.crear_pedido(usuario=None, cliente=cliente, canal='web', **datos)
        for linea in lineas:
            producto = Producto.objects.filter(sku=linea['sku']).first()
            if producto is None:
                raise ValidationError({'lineas': f"No hay producto {linea['sku']}"})
            comercial.guardar_linea(usuario=None, pedido_id=pedido.pk, producto=producto, cantidad=linea['cantidad'], descuento=0)
        pedido.refresh_from_db()
    return pedido
