"""Pruebas de aceptación de los casos de uso de cumplimiento.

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

CUM = '/api/v1/cumplimiento/'


def _sql(consulta, *params):
    with connection.cursor() as cur:
        cur.execute(consulta, params)
        return cur.fetchone() if cur.description else None


@pytest.fixture
def cum(en_finca):
    """Un cliente de la API por rol (administrador, encargado y vendedor) en la primera finca."""
    usuario_id, predio_id = _sql('select u.id, f.predio_id from nucleo.usuario u cross join lateral nucleo.predios_del_usuario(u.id) f order by 2, 1 limit 1')
    en_finca(predio=predio_id, usuario=usuario_id)
    clientes = {}
    for rol in ('administrador', 'encargado_finca', 'vendedor'):
        persona = _sql("insert into nucleo.usuario (nombre_completo, correo, contrasena_hash) values ('Prueba CUM', %s, 'x') returning id",
                       f'{rol}-cum@prueba.local')[0]
        _sql('insert into nucleo.usuario_rol (usuario_id, rol_id) select %s, id from nucleo.rol where codigo = %s', persona, rol)
        c = APIClient()
        c.credentials(HTTP_AUTHORIZATION=f"Bearer {emitir_tokens(get_user_model().objects.get(pk=persona), predio_id)['acceso']}")
        clientes[rol] = c
    return clientes


def _crear(api, ruta, datos):
    r = api.post(CUM + ruta, datos, format='json')
    assert r.status_code == 201, r.data
    return r.data['id']


def _norma(admin):
    """CUM-01: norma de prueba con dos requisitos sin regla (se evalúan con evidencias a mano, 2a)."""
    norma = _crear(admin, 'normas/', {'codigo': 'PRB_CUM', 'nombre': 'Norma de prueba', 'entidad': 'ICA', 'referencia': 'Prueba',
                                      'obligatoria': False})
    r1 = _crear(admin, 'requisitos/', {'norma': norma, 'codigo': 'PRB-01', 'descripcion': 'Cerco perimetral', 'tipo_evidencia': 'inspeccion'})
    r2 = _crear(admin, 'requisitos/', {'norma': norma, 'codigo': 'PRB-02', 'descripcion': 'Pozo séptico', 'tipo_evidencia': 'inspeccion'})
    return norma, r1, r2


def test_cum_01_cargar_normas_requisitos_flujo_principal(cum):
    """CUM-01 · El administrador carga la norma y sus requisitos; la regla de evidencia se revisa (422 si no es
    competencia:, documento: o registro: de una tabla que exista). El encargado no carga normas (403)."""
    admin = cum['administrador']
    norma, _, _ = _norma(admin)
    _crear(admin, 'requisitos/', {'norma': norma, 'codigo': 'PRB-03', 'descripcion': 'Cosechas', 'tipo_evidencia': 'registro',
                                  'regla_evidencia': 'registro:produccion.cosecha', 'vigencia_dias': 30})
    for regla in ('registro:produccion.no_existe', 'foto:cerco'):
        r = admin.post(CUM + 'requisitos/', {'norma': norma, 'codigo': 'PRB-04', 'descripcion': 'X', 'tipo_evidencia': 'registro',
                                             'regla_evidencia': regla}, format='json')
        assert r.status_code == 422 and 'no es v' in str(r.data), r.data
    assert cum['encargado_finca'].post(CUM + 'normas/', {}, format='json').status_code == 403


def test_cum_02_abrir_expediente_cumplimiento_flujo_principal(cum):
    """CUM-02 · El administrador abre el expediente de la norma; 1a: ISO 21001 depende de una función apagada (422)."""
    admin = cum['administrador']
    norma, _, _ = _norma(admin)
    _crear(admin, 'expedientes/', {'norma': norma})
    iso = _sql("select id from cumplimiento.norma where codigo = 'ISO_21001'")[0]
    r = admin.post(CUM + 'expedientes/', {'norma': iso}, format='json')
    assert r.status_code == 422 and 'iso_21001' in str(r.data), r.data
    assert cum['encargado_finca'].post(CUM + 'expedientes/', {'norma': norma}, format='json').status_code == 403


def test_cum_03_evaluar_expediente_contra_evidencia_flujo_principal(cum):
    """CUM-03 y CUM-04 de punta a punta: sin evidencias faltan los dos requisitos. El encargado adjunta la evidencia del
    cerco (vence en un mes) y marca el pozo como no aplica: ya no falta nada. Cuando la evidencia vence, el cerco pasa a
    no cumple y se avisa al administrador (4a)."""
    admin, encargado = cum['administrador'], cum['encargado_finca']
    norma, r1, r2 = _norma(admin)
    expediente = _crear(admin, 'expedientes/', {'norma': norma})
    r = encargado.post(f'{CUM}expedientes/{expediente}/evaluar/')
    assert r.status_code == 200 and r.data['faltan'] == 2 and len(r.data['evaluaciones']) == 2, r.data
    evaluacion = {e['requisito']: e['id'] for e in r.data['evaluaciones']}
    evidencia = _crear(encargado, 'evidencias-requisito/', {'evaluacion': evaluacion[r1], 'descripcion': 'Foto del cerco',
                                                            'registro_tabla': 'nucleo.zona', 'registro_id': 1,
                                                            'vence_en': str(_sql('select current_date + 30')[0])})
    assert encargado.patch(f'{CUM}evaluaciones-requisito/{evaluacion[r2]}/', {'estado': 'no_aplica'}, format='json').status_code == 200
    r = encargado.post(f'{CUM}expedientes/{expediente}/evaluar/')
    assert r.data['faltan'] == 0 and {e['id']: e['estado'] for e in r.data['evaluaciones']}[evaluacion[r1]] == 'cumple', r.data
    _sql("update cumplimiento.evidencia_requisito set vence_en = current_date - 1 where id = %s", evidencia)
    r = encargado.post(f'{CUM}expedientes/{expediente}/evaluar/')
    assert r.data['faltan'] == 1 and {e['id']: e['estado'] for e in r.data['evaluaciones']}[evaluacion[r2]] == 'no_aplica', r.data
    assert _sql("select count(*) from nucleo.evento_salida where tipo_evento = 'cumplimiento.requisito_no_cumple' and entidad_id = %s",
                evaluacion[r1])[0] == 1


def test_cum_04_sin_permiso_403(cum):
    """El vendedor consulta el expediente pero no adjunta evidencias ni cambia evaluaciones (403)."""
    assert cum['vendedor'].get(CUM + 'evidencias-requisito/').status_code == 200
    assert cum['vendedor'].post(CUM + 'evidencias-requisito/', {}, format='json').status_code == 403


def test_cum_07_vigilar_obligacion_granja_avicola_biosegura_flujo_principal(cum):
    """CUM-07 · La consulta muestra aves, umbral y situación; con 200 aves o más sin certificado la tarea alerta una sola
    vez en el día."""
    r = cum['administrador'].get(CUM + 'granja-biosegura/')
    assert r.status_code == 200 and r.data['umbral_obligatorio'] == 200, r.data
    if r.data['aves_postura_levante'] < 200:
        especie = _sql("select id from produccion.especie where grupo = 'ave' order by id limit 1")[0]
        zona = _sql("insert into nucleo.zona (codigo, nombre, tipo_zona) values ('PRB-GAL-C', 'Galpón prueba', 'galpon') returning id")[0]
        _sql("insert into produccion.lote_animal (codigo, especie_id, zona_id, proposito, fecha_ingreso, cantidad_inicial, cantidad_actual) "
             "values ('PRB-AV-C', %s, %s, 'postura', '2026-11-01', 250, 250)", especie, zona)
    situacion = cum['administrador'].get(CUM + 'granja-biosegura/').data['situacion']
    alerta = situacion.startswith('alerta')
    assert _sql('select cumplimiento.vigilar_granja_biosegura()')[0] is alerta
    _sql('select cumplimiento.vigilar_granja_biosegura()')
    assert _sql("select count(*) from nucleo.evento_salida where tipo_evento = 'cumplimiento.granja_biosegura_alerta' "
                'and creado_en::date = current_date')[0] == (1 if alerta else 0)


@pytest.mark.skip(reason='CUM-05: por construir')
def test_cum_05_registrar_auditoria_externa_no_conformidades_flujo_principal():
    """CUM-05 · Registrar una auditoría externa y sus no conformidades"""


@pytest.mark.skip(reason='CUM-06: por construir')
def test_cum_06_ejecutar_verificar_acciones_correctivas_flujo_principal():
    """CUM-06 · Ejecutar y verificar acciones correctivas"""
