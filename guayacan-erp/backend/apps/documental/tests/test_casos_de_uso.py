"""Pruebas de aceptación de los casos de uso de documental.

Cada función es la prueba del flujo principal de un caso de uso, con sus flujos alternos.
Corra pytest desde la carpeta backend (necesita la base cargada; ver INSTALAR.md)."""
import pytest
from django.contrib.auth import get_user_model
from django.db import connection, transaction
from rest_framework.test import APIClient

from apps.documental import services
from guayacan.autenticacion import emitir_tokens

DOCUMENTOS = '/api/v1/documental/documentos/'
VIGENTES = '/api/v1/documental/vigentes/'


def _sql(consulta, *params):
    with connection.cursor() as cur:
        cur.execute(consulta, params)
        return cur.fetchone() if cur.description else None


@pytest.fixture
def doc(en_finca):
    """Un cliente de la API por rol (administrador, encargado y vendedor) en la primera finca."""
    usuario_id, predio_id = _sql('select u.id, f.predio_id from nucleo.usuario u cross join lateral nucleo.predios_del_usuario(u.id) f order by 2, 1 limit 1')
    en_finca(predio=predio_id, usuario=usuario_id)
    clientes = {}
    for rol in ('administrador', 'encargado_finca', 'vendedor'):
        persona = _sql("insert into nucleo.usuario (nombre_completo, correo, contrasena_hash) values ('Prueba DOC', %s, 'x') returning id",
                       f'{rol}-doc@prueba.local')[0]
        _sql('insert into nucleo.usuario_rol (usuario_id, rol_id) select %s, id from nucleo.rol where codigo = %s', persona, rol)
        c = APIClient()
        c.credentials(HTTP_AUTHORIZATION=f"Bearer {emitir_tokens(get_user_model().objects.get(pk=persona), predio_id)['acceso']}")
        clientes[rol] = c
    return clientes


def _documento(api, codigo='PRT-BIO', **cambios):
    r = api.post(DOCUMENTOS, {'codigo': codigo, 'titulo': 'Protocolo de bioseguridad', 'tipo': 'protocolo', **cambios}, format='json')
    assert r.status_code == 201, r.data
    return r.data['id']


def _version(api, documento, numero, **cambios):
    r = api.post(f'{DOCUMENTOS}{documento}/versiones/', {'version': numero, 'archivo_url': f's3://documental/prt-bio-v{numero}.pdf',
                                                         'hash_sha256': str(numero) * 64, **cambios}, format='json')
    assert r.status_code == 201 and r.data['estado'] == 'borrador', r.data
    return r.data['id']


def _accion(api, documento, version, accion):
    return api.post(f'{DOCUMENTOS}{documento}/versiones/{version}/{accion}/')


def test_doc_01_publicar_documento_version_aprobada_flujo_principal(doc):
    """DOC-01 de punta a punta: el encargado crea el protocolo, sube la versión 1 y la envía a revisión; él mismo no la
    aprueba (otra persona), el administrador sí. La versión 2 aprobada vuelve obsoleta la 1 y avisa a la base de
    conocimiento. 3a: el archivo de una aprobada no cambia."""
    encargado, admin = doc['encargado_finca'], doc['administrador']
    documento = _documento(encargado)
    v1 = _version(encargado, documento, 1)
    r = _accion(encargado, documento, v1, 'enviar')
    assert r.status_code == 200 and r.data['estado'] == 'en_revision' and r.data['enviada_por'], r.data
    r = _accion(encargado, documento, v1, 'aprobar')
    assert r.status_code == 422 and 'distinta' in str(r.data), r.data
    r = _accion(admin, documento, v1, 'aprobar')
    assert r.status_code == 200 and r.data['estado'] == 'aprobada' and r.data['aprobada_por'], r.data
    v2 = _version(encargado, documento, 2)
    assert _accion(encargado, documento, v2, 'enviar').status_code == 200
    assert _accion(admin, documento, v2, 'aprobar').status_code == 200
    estados = _sql('select string_agg(estado, \',\' order by version) from documental.version_documento where documento_id = %s', documento)
    assert estados == ('obsoleta,aprobada',)
    assert _sql("select count(*) from nucleo.evento_salida where tipo_evento = 'documental.version_aprobada' and entidad_id = %s", v2)[0] == 1
    r = encargado.patch(f'{DOCUMENTOS}{documento}/versiones/{v2}/', {'archivo_url': 's3://otro.pdf'}, format='json')
    assert r.status_code == 422 and 'no cambia su archivo' in str(r.data), r.data


def test_doc_01_estados_invalidos_422(doc):
    """Un borrador no se aprueba sin pasar por revisión; el estado no se cambia por el CRUD; 1a: un documento con datos
    personales exige finalidad y tiempo de conservación."""
    encargado, admin = doc['encargado_finca'], doc['administrador']
    documento = _documento(encargado)
    v1 = _version(encargado, documento, 1)
    r = _accion(admin, documento, v1, 'aprobar')
    assert r.status_code == 422 and 'en revisi' in str(r.data), r.data
    encargado.patch(f'{DOCUMENTOS}{documento}/versiones/{v1}/', {'estado': 'aprobada'}, format='json')
    assert _sql('select estado from documental.version_documento where id = %s', v1) == ('borrador',)
    r = encargado.post(DOCUMENTOS, {'codigo': 'CTR-01', 'titulo': 'Contrato', 'tipo': 'contrato', 'contiene_datos_personales': True},
                       format='json')
    assert r.status_code == 422, r.data
    _documento(encargado, 'CTR-02', tipo='contrato', contiene_datos_personales=True, finalidad='Relación laboral',
               conservar_hasta='2036-12-31')


def test_doc_01_sin_permiso_403(doc):
    """El vendedor consulta documentos pero no los crea, no sube versiones ni las aprueba (403)."""
    documento = _documento(doc['encargado_finca'])
    v1 = _version(doc['encargado_finca'], documento, 1)
    vendedor = doc['vendedor']
    assert vendedor.get(DOCUMENTOS).status_code == 200
    assert vendedor.post(DOCUMENTOS, {'codigo': 'X', 'titulo': 'X', 'tipo': 'otro'}, format='json').status_code == 403
    assert vendedor.post(f'{DOCUMENTOS}{documento}/versiones/', {}, format='json').status_code == 403
    assert _accion(vendedor, documento, v1, 'enviar').status_code == 403


def _aprobada(doc, codigo, vence_en=None, **cambios):
    documento = _documento(doc['encargado_finca'], codigo, **cambios)
    version = _version(doc['encargado_finca'], documento, 1, **({'vence_en': vence_en} if vence_en else {}))
    _accion(doc['encargado_finca'], documento, version, 'enviar')
    assert _accion(doc['administrador'], documento, version, 'aprobar').status_code == 200
    return documento, version


def test_doc_02_vincular_documentos_vigilar_vencimientos_flujo_principal(doc):
    """DOC-02 de punta a punta: la póliza vence en 15 días; se vincula a una zona; el tablero la marca por vencer y la
    tarea de la noche avisa una sola vez a 15 días (correrla dos veces no repite el aviso)."""
    vence = _sql("select current_date + 15")[0]
    poliza, version = _aprobada(doc, 'POL-01', vence_en=str(vence), tipo='poliza')
    r = doc['encargado_finca'].post('/api/v1/documental/vinculos-documento/', {'documento': poliza, 'registro_tabla': 'nucleo.zona',
                                                                                'registro_id': 1}, format='json')
    assert r.status_code == 201, r.data
    fila = next(f for f in doc['encargado_finca'].get(VIGENTES, {'situacion': 'por_vencer'}).data if f['documento_id'] == poliza)
    assert (fila['situacion'], fila['dias_para_vencer']) == ('por_vencer', 15), fila
    assert _sql('select documental.avisar_vencimientos()')[0] >= 1
    _sql('select documental.avisar_vencimientos()')
    assert _sql("select count(*), min(carga->>'dias') from nucleo.evento_salida where tipo_evento = 'documental.documento_por_vencer' "
                'and entidad_id = %s', version) == (1, '15')


def test_doc_03_consultar_documentos_vigentes_flujo_principal(doc):
    """DOC-03 · Se busca por código o título y se ve solo la versión aprobada. 1a: un agente solo recibe lo autorizado
    para agentes y no vencido; la función de la base rechaza el resto."""
    autorizado, _ = _aprobada(doc, 'PRT-SAN', uso_agentes=True)
    privado, _ = _aprobada(doc, 'PRT-INT')
    vencido, _ = _aprobada(doc, 'PRT-OLD', vence_en='2020-01-01', uso_agentes=True)
    r = doc['vendedor'].get(VIGENTES, {'q': 'PRT-'})
    assert r.status_code == 200 and {autorizado, privado, vencido} <= {f['documento_id'] for f in r.data}, r.data
    para_agente = {f['documento_id'] for f in services.doc_02_vigentes(agente=True)}
    assert autorizado in para_agente and not para_agente & {privado, vencido}
    assert _sql('select documental.documento_para_agente(%s)', autorizado)[0].startswith('s3://')
    with pytest.raises(Exception, match='autorizado para agentes'), transaction.atomic():
        _sql('select documental.documento_para_agente(%s)', privado)
    assert doc['vendedor'].get(VIGENTES, {'situacion': 'otra'}).status_code == 400
