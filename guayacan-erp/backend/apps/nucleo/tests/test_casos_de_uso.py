"""Pruebas de aceptación de los casos de uso de nucleo.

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

NUC = '/api/v1/nucleo/'


def _sql(consulta, *params):
    with connection.cursor() as cur:
        cur.execute(consulta, params)
        return cur.fetchone() if cur.description else None


@pytest.fixture
def nuc(en_finca):
    """Un cliente de la API por rol (administrador y operario) en la primera finca, con su id de usuario."""
    usuario_id, predio_id = _sql('select u.id, f.predio_id from nucleo.usuario u cross join lateral nucleo.predios_del_usuario(u.id) f order by 2, 1 limit 1')
    en_finca(predio=predio_id, usuario=usuario_id)
    clientes = {}
    for rol in ('administrador', 'operario_granja'):
        persona = _sql("insert into nucleo.usuario (nombre_completo, correo, contrasena_hash) values ('Prueba NUC', %s, 'x') returning id",
                       f'{rol}-nuc@prueba.local')[0]
        _sql('insert into nucleo.usuario_rol (usuario_id, rol_id) select %s, id from nucleo.rol where codigo = %s', persona, rol)
        c = APIClient()
        c.credentials(HTTP_AUTHORIZATION=f"Bearer {emitir_tokens(get_user_model().objects.get(pk=persona), predio_id)['acceso']}")
        clientes[rol] = (c, persona)
    return clientes


def _rol(codigo):
    return _sql('select id from nucleo.rol where codigo = %s', codigo)[0]


def test_nuc_02_gestionar_usuarios_roles_permisos_flujo_principal(nuc):
    """NUC-02 de punta a punta: el administrador crea a Lucía (sin contraseña usable: la fija con el enlace) y le da el rol
    vendedor en la finca; desde ahí la ve en la lista. 1a: crearla otra vez con el mismo correo devuelve la misma
    persona (200). 3a: darle contador deja una alerta alta de escalada de privilegios."""
    admin, _ = nuc['administrador']
    r = admin.post(NUC + 'usuarios/', {'nombre_completo': 'Lucía Prueba', 'correo': 'lucia-nuc@prueba.local'}, format='json')
    assert r.status_code == 201 and 'password' not in r.data, r.data
    lucia = r.data['id']
    assert not get_user_model().objects.get(pk=lucia).has_usable_password()
    assert lucia not in [u['id'] for u in admin.get(NUC + 'usuarios/', {'tamano': 500}).data['results']]
    r = admin.post(f'{NUC}usuarios/{lucia}/roles/', {'rol': _rol('vendedor')}, format='json')
    assert r.status_code == 201 and r.data['usuario'] == lucia, r.data
    assert lucia in [u['id'] for u in admin.get(NUC + 'usuarios/', {'tamano': 500}).data['results']]
    r = admin.post(NUC + 'usuarios/', {'nombre_completo': 'Otra', 'correo': 'LUCIA-nuc@prueba.local'}, format='json')
    assert r.status_code == 200 and r.data['id'] == lucia and r.data['nombre_completo'] == 'Lucía Prueba', r.data
    assert admin.post(f'{NUC}usuarios/{lucia}/roles/', {'rol': _rol('contador')}, format='json').status_code == 201
    assert _sql("select severidad from seguridad.alerta_seguridad where tipo = 'escalada_privilegios' and usuario_id = %s "
                "and detalle->>'rol' = 'contador'", lucia) == ('alta',)


def test_nuc_02_sin_permiso_no_escala_privilegios(nuc):
    """Un operario no se da el rol administrador, no crea usuarios, no cambia permisos de un rol ni se vuelve superusuario
    (403). Ni el administrador vuelve superusuario a nadie por la API."""
    operario, yo = nuc['operario_granja']
    assert operario.post(f'{NUC}usuarios/{yo}/roles/', {'rol': _rol('administrador')}, format='json').status_code == 403
    assert operario.post(NUC + 'usuarios/', {'nombre_completo': 'X', 'correo': 'x-nuc@prueba.local'}, format='json').status_code == 403
    permiso = _sql("select id from nucleo.permiso where codigo = 'nucleo.gestionar_usuarios'")[0]
    assert operario.post(f"{NUC}roles/{_rol('operario_granja')}/permisos/", {'permiso': permiso}, format='json').status_code == 403
    assert operario.patch(f'{NUC}usuarios/{yo}/', {'es_superusuario': True}, format='json').status_code == 403
    admin, _ = nuc['administrador']
    r = admin.patch(f'{NUC}usuarios/{yo}/', {'es_superusuario': True}, format='json')
    assert r.status_code == 200 and r.data['es_superusuario'] is False, r.data
    assert _sql("select count(*) from nucleo.usuario_rol ur join nucleo.rol r on r.id = ur.rol_id "
                "where ur.usuario_id = %s and r.codigo = 'administrador'", yo)[0] == 0




@pytest.mark.skip(reason='NUC-01: por construir')
def test_nuc_01_configurar_finca_zonas_mapa_flujo_principal():
    """NUC-01 · Configurar la finca, sus zonas y el mapa"""


@pytest.mark.skip(reason='NUC-03: por construir')
def test_nuc_03_administrar_parametros_vigencia_flujo_principal():
    """NUC-03 · Administrar parámetros con vigencia"""


@pytest.mark.skip(reason='NUC-04: por construir')
def test_nuc_04_encender_apagar_funcion_finca_flujo_principal():
    """NUC-04 · Encender o apagar una función de la finca"""


@pytest.mark.skip(reason='NUC-05: por construir')
def test_nuc_05_sincronizar_registros_capturados_sin_conexion_flujo_principal():
    """NUC-05 · Sincronizar registros capturados sin conexión"""


@pytest.mark.skip(reason='NUC-06: por construir')
def test_nuc_06_consultar_auditoria_cambios_flujo_principal():
    """NUC-06 · Consultar la auditoría de cambios"""


@pytest.mark.skip(reason='NUC-07: por construir')
def test_nuc_07_registrar_nota_voz_campo_confirmarla_flujo_principal():
    """NUC-07 · Registrar una nota de voz en campo y confirmarla"""


@pytest.mark.skip(reason='NUC-08: por construir')
def test_nuc_08_practicar_finca_aprendizaje_flujo_principal():
    """NUC-08 · Practicar en la finca de aprendizaje"""


@pytest.mark.skip(reason='NUC-09: por construir')
def test_nuc_09_publicar_eventos_integracion_flujo_principal():
    """NUC-09 · Publicar los eventos de integración"""


@pytest.mark.skip(reason='NUC-10: por construir')
def test_nuc_10_administrar_llaves_api_b2b_webhooks_flujo_principal():
    """NUC-10 · Administrar llaves de API B2B y webhooks"""
