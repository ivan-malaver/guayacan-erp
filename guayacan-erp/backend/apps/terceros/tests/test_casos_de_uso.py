"""Pruebas de aceptación de los casos de uso de terceros.

Cada función es la prueba del flujo principal de un caso de uso. Están marcadas con @pytest.mark.skip
(«saltar») porque el caso aún no está construido. Al construirlo:
1. Quite la línea @pytest.mark.skip.
2. Escriba la prueba del flujo principal y agregue una por cada flujo alterno de la especificación.
3. Corra pytest desde la carpeta backend (necesita la base cargada; ver INSTALAR.md)."""
import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from rest_framework.test import APIClient

from guayacan.autenticacion import emitir_tokens

TERCEROS = '/api/v1/terceros/terceros/'


def _sql(consulta, *params):
    with connection.cursor() as cur:
        cur.execute(consulta, params)
        return cur.fetchone() if cur.description else None


@pytest.fixture
def ter(en_finca):
    """Un cliente de la API por rol (administrador, contador, vendedor y operario) en la primera finca."""
    usuario_id, predio_id = _sql('select u.id, f.predio_id from nucleo.usuario u cross join lateral nucleo.predios_del_usuario(u.id) f order by 2, 1 limit 1')
    en_finca(predio=predio_id, usuario=usuario_id)
    clientes = {}
    for rol in ('administrador', 'contador', 'vendedor', 'operario_granja'):
        persona = _sql("insert into nucleo.usuario (nombre_completo, correo, contrasena_hash) values ('Prueba TER', %s, 'x') returning id",
                       f'{rol}-ter@prueba.local')[0]
        _sql('insert into nucleo.usuario_rol (usuario_id, rol_id) select %s, id from nucleo.rol where codigo = %s', persona, rol)
        c = APIClient()
        c.credentials(HTTP_AUTHORIZATION=f"Bearer {emitir_tokens(get_user_model().objects.get(pk=persona), predio_id)['acceso']}")
        clientes[rol] = c
    return clientes


def test_ter_01_registrar_tercero_persona_empresa_flujo_principal(ter):
    """TER-01 de punta a punta: el vendedor busca la empresa por documento, no existe, la crea con su NIT y la base
    calcula el dígito de verificación; buscarla otra vez la encuentra y crearla de nuevo no duplica (1a, 409)."""
    vendedor = ter['vendedor']
    assert vendedor.get(TERCEROS, {'documento': '811000001'}).data['count'] == 0
    r = vendedor.post(TERCEROS, {'tipo_persona': 'juridica', 'tipo_documento': 'NIT', 'numero_documento': '811000001',
                                 'razon_social': 'Hotel La Ceiba SAS', 'correo': 'compras@laceiba.test'}, format='json')
    assert r.status_code == 201 and r.data['digito_verificacion'] == '1', r.data
    assert r.data['correo'] == 'compras@laceiba.test', 'el contacto de una empresa no necesita autorización'
    encontrado = vendedor.get(TERCEROS, {'documento': '811000001'}).data
    assert encontrado['count'] == 1 and encontrado['results'][0]['id'] == r.data['id']
    assert vendedor.post(TERCEROS, {'tipo_persona': 'juridica', 'tipo_documento': 'NIT', 'numero_documento': '811000001',
                                    'razon_social': 'Otra'}, format='json').status_code == 409


def test_ter_01_persona_sin_autorizacion_se_guarda_sin_contacto(ter):
    """2a: la persona sin autorización de datos queda sin teléfono, correo ni WhatsApp; con la autorización registrada,
    el contacto se guarda."""
    contador = ter['contador']
    r = contador.post(TERCEROS, {'tipo_persona': 'natural', 'tipo_documento': 'CC', 'numero_documento': '1085000111',
                                 'nombres': 'Rosa', 'apellidos': 'Pérez', 'telefono': '3001234567', 'correo': 'rosa@prueba.test'},
                      format='json')
    assert r.status_code == 201 and (r.data['telefono'], r.data['correo']) == (None, None), r.data
    tercero = r.data['id']
    _sql("insert into terceros.consentimiento_datos (tercero_id, finalidad, version_politica, otorgado, medio, otorgado_en) "
         "values (%s, 'atencion_pedidos', 'v1', true, 'web', now())", tercero)
    r = contador.patch(f'{TERCEROS}{tercero}/', {'telefono': '3001234567'}, format='json')
    assert r.status_code == 200 and r.data['telefono'] == '3001234567', r.data


@pytest.mark.parametrize('datos, mensaje', [
    ({'tipo_persona': 'juridica', 'tipo_documento': 'NIT', 'numero_documento': '811000001', 'digito_verificacion': '3',
      'razon_social': 'X'}, 'es 1, no 3'),
    ({'tipo_persona': 'juridica', 'tipo_documento': 'NIT', 'numero_documento': '811000001-1', 'razon_social': 'X'}, 'solo n'),
    ({'tipo_persona': 'juridica', 'tipo_documento': 'NIT', 'numero_documento': '811000001'}, 'social'),
    ({'tipo_persona': 'natural', 'tipo_documento': 'CC', 'numero_documento': '1085000222'}, 'nombres'),
])
def test_ter_01_datos_invalidos_422(ter, datos, mensaje):
    """El dígito de verificación equivocado, el NIT con guion o sin razón social y la persona sin nombres: 422."""
    r = ter['vendedor'].post(TERCEROS, datos, format='json')
    assert r.status_code == 422 and mensaje in str(r.data), r.data


def test_ter_01_sin_permiso_403(ter):
    """El operario consulta terceros pero no los crea (403)."""
    assert ter['operario_granja'].get(TERCEROS).status_code == 200
    assert ter['operario_granja'].post(TERCEROS, {'tipo_persona': 'natural', 'nombres': 'X'}, format='json').status_code == 403


@pytest.mark.skip(reason='TER-02: por construir')
def test_ter_02_registrar_revocar_autorizacion_datos_flujo_principal():
    """TER-02 · Registrar y revocar una autorización de datos"""


@pytest.mark.skip(reason='TER-03: por construir')
def test_ter_03_atender_solicitud_titular_datos_flujo_principal():
    """TER-03 · Atender una solicitud del titular de datos"""


@pytest.mark.skip(reason='TER-04: por construir')
def test_ter_04_gestionar_clientes_proveedores_empleados_flujo_principal():
    """TER-04 · Gestionar clientes, proveedores y empleados"""
