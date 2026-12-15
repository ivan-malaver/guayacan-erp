"""Pruebas de aceptación de los casos de uso de riego.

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

RIEGO = '/api/v1/riego/'


def _sql(consulta, *params):
    with connection.cursor() as cur:
        cur.execute(consulta, params)
        return cur.fetchone() if cur.description else None


@pytest.fixture
def rie(en_finca):
    """Un cliente de la API por rol (administrador, encargado, operario y vendedor) y una zona de la finca."""
    usuario_id, predio_id = _sql('select u.id, f.predio_id from nucleo.usuario u cross join lateral nucleo.predios_del_usuario(u.id) f order by 2, 1 limit 1')
    en_finca(predio=predio_id, usuario=usuario_id)
    clientes = {}
    for rol in ('administrador', 'encargado_finca', 'operario_granja', 'vendedor'):
        persona = _sql("insert into nucleo.usuario (nombre_completo, correo, contrasena_hash) values ('Prueba RIE', %s, 'x') returning id",
                       f'{rol}-rie@prueba.local')[0]
        _sql('insert into nucleo.usuario_rol (usuario_id, rol_id) select %s, id from nucleo.rol where codigo = %s', persona, rol)
        c = APIClient()
        c.credentials(HTTP_AUTHORIZATION=f"Bearer {emitir_tokens(get_user_model().objects.get(pk=persona), predio_id)['acceso']}")
        clientes[rol] = c
    clientes['zona'] = _sql('select id from nucleo.zona order by id limit 1')[0]
    return clientes


def _crear(api, ruta, datos):
    r = api.post(RIEGO + ruta, datos, format='json')
    assert r.status_code == 201, r.data
    return r.data


def _red(rie):
    """RIE-01: nacedero con concesión, tanque, sistema de goteo de 12 L/min y su válvula manual."""
    encargado = rie['encargado_finca']
    fuente = _crear(encargado, 'fuentes-agua/', {'nombre': 'Nacedero La Ceiba', 'tipo': 'nacedero', 'numero_concesion': 'CORPONARINO-123'})
    tanque = _crear(encargado, 'tanques/', {'codigo': 'TQ-1', 'capacidad_litros': 5000, 'fuente_agua': fuente['id']})
    sistema = _crear(encargado, 'sistemas-riego/', {'nombre': 'Goteo cacao', 'tipo': 'goteo', 'tanque': tanque['id'], 'caudal_l_min': '12'})
    return _crear(encargado, 'valvulas/', {'sistema_riego': sistema['id'], 'codigo': 'V-1', 'zona': rie['zona']})


def test_rie_01_configurar_fuentes_tanques_sistemas_valvulas_flujo_principal(rie):
    """RIE-01 de punta a punta: el encargado registra la red; 3a: la electroválvula sin actuador queda manual. El vendedor
    la consulta pero no la cambia (403)."""
    valvula = _red(rie)
    assert valvula['tipo'] == 'manual'
    r = rie['encargado_finca'].post(RIEGO + 'valvulas/', {'sistema_riego': valvula['sistema_riego'], 'codigo': 'EV-1', 'zona': rie['zona'],
                                                         'tipo': 'electrovalvula'}, format='json')
    assert r.status_code == 201 and r.data['tipo'] == 'manual', r.data
    assert rie['vendedor'].get(RIEGO + 'valvulas/').status_code == 200
    assert rie['vendedor'].post(RIEGO + 'tanques/', {'codigo': 'X', 'capacidad_litros': 1}, format='json').status_code == 403


def test_rie_02_registrar_riego_manual_flujo_principal(rie):
    """RIE-02 de punta a punta: el operario riega 25 minutos con la válvula V-1; la base estima 12 L/min × 25 = 300 litros
    y guarda quién registró. Si midió los litros, se respetan. Fin antes del inicio: 422. El vendedor no registra (403)."""
    valvula = _red(rie)
    operario = rie['operario_granja']
    r = operario.post(RIEGO + 'eventos-riego/', {'valvula': valvula['id'], 'inicio': '2026-12-15T06:00:00-05:00',
                                                 'fin': '2026-12-15T06:25:00-05:00', 'modo': 'manual'}, format='json')
    assert r.status_code == 201 and r.data['litros_estimados'] == '300.0' and r.data['registrado_por'], r.data
    r = operario.post(RIEGO + 'eventos-riego/', {'valvula': valvula['id'], 'inicio': '2026-12-15T07:00:00-05:00',
                                                 'fin': '2026-12-15T07:10:00-05:00', 'modo': 'manual', 'litros_estimados': '95'},
                      format='json')
    assert r.status_code == 201 and r.data['litros_estimados'] == '95.0', r.data
    r = operario.post(RIEGO + 'eventos-riego/', {'valvula': valvula['id'], 'inicio': '2026-12-15T07:00:00-05:00',
                                                 'fin': '2026-12-15T06:00:00-05:00', 'modo': 'manual'}, format='json')
    assert r.status_code == 422 and 'despu' in str(r.data), r.data
    assert rie['vendedor'].post(RIEGO + 'eventos-riego/', {}, format='json').status_code == 403




@pytest.mark.skip(reason='RIE-03: por construir')
def test_rie_03_regar_automaticamente_reglas_flujo_principal():
    """RIE-03 · Regar automáticamente por reglas"""
