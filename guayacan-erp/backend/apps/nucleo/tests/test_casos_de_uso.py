"""Pruebas de aceptación de los casos de uso de nucleo.

Cada función es la prueba del flujo principal de un caso de uso. Están marcadas con @pytest.mark.skip
(«saltar») porque el caso aún no está construido. Al construirlo:
1. Quite la línea @pytest.mark.skip.
2. Escriba la prueba del flujo principal y agregue una por cada flujo alterno de la especificación.
3. Corra pytest desde la carpeta backend (necesita la base cargada; ver INSTALAR.md)."""
import pytest
import redis
from django.contrib.auth import get_user_model
from django.db import connection, transaction
from rest_framework.test import APIClient

from guayacan import tareas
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




PARAMETROS = NUC + 'parametros/'


def _parametro(api, clave, valor, desde):
    r = api.post(PARAMETROS, {'clave': clave, 'valor': valor, 'tipo_dato': 'entero', 'vigente_desde': desde}, format='json')
    assert r.status_code == 201, r.data
    return r.data


def test_nuc_03_administrar_parametros_vigencia_flujo_principal(nuc):
    """NUC-03 de punta a punta: el contador registra 10 desde enero y 12 desde julio; el de enero queda vigente hasta el
    30 de junio, el historial muestra los dos y la base lee el que rige en cada fecha. 3a: el IVA propio de la finca no
    toca el nacional. Un valor no se edita (405)."""
    admin, _ = nuc['administrador']
    enero = _parametro(admin, 'prb_nuc03', '10', '2026-01-01')
    julio = _parametro(admin, 'prb_nuc03', '12', '2026-07-01')
    assert julio['predio'] and julio['vigente_hasta'] is None
    historial = admin.get(PARAMETROS, {'clave': 'prb_nuc03'}).data['results']
    assert [(p['id'], p['vigente_hasta']) for p in historial] == [(julio['id'], None), (enero['id'], '2026-06-30')], historial
    assert _sql("select nucleo.parametro_valor('prb_nuc03', '2026-03-01'), nucleo.parametro_valor('prb_nuc03', '2026-08-01')") == (10, 12)
    nacional = _sql("select id from nucleo.parametro where clave = 'iva_general' and predio_id is null and vigente_hasta is null")[0]
    _parametro(admin, 'iva_general', '5', '2026-01-01')
    assert _sql("select nucleo.parametro_valor('iva_general', '2026-12-01')")[0] == 5
    assert _sql('select vigente_hasta from nucleo.parametro where id = %s', nacional) == (None,)
    assert admin.patch(f"{PARAMETROS}{julio['id']}/", {'valor': '13'}, format='json').status_code == 405


def test_nuc_03_fecha_con_periodos_cerrados_advierte(nuc):
    """3b: con un periodo contable cerrado después de la fecha, la respuesta advierte que los cierres no se recalculan."""
    admin, _ = nuc['administrador']
    assert _parametro(admin, 'prb_nuc03b', '1', '2099-01-01')['advertencia'] is None
    _sql('insert into finanzas.periodo_contable (anio, mes) values (2020, 2) on conflict do nothing')
    _sql("update finanzas.periodo_contable set estado = 'cerrado' where anio = 2020 and mes = 2 and estado = 'abierto'")
    assert 'no se recalculan' in _parametro(admin, 'prb_nuc03b', '2', '2020-01-15')['advertencia']


def test_nuc_03_sin_permiso_403(nuc):
    """El operario consulta parámetros pero no los registra (403)."""
    operario, _ = nuc['operario_granja']
    assert operario.get(PARAMETROS).status_code == 200
    assert operario.post(PARAMETROS, {'clave': 'x', 'valor': '1', 'tipo_dato': 'entero', 'vigente_desde': '2026-01-01'},
                         format='json').status_code == 403


def test_nuc_04_encender_apagar_funcion_finca_flujo_principal(nuc):
    """NUC-04 de punta a punta: el administrador ve las funciones, enciende reconocimiento facial (la base guarda quién y
    cuándo) y la regla que la exige la deja pasar; apagada, la base responde «no está activa» (3a). El operario no la
    cambia (403) y lo demás de la función no se edita."""
    admin, admin_id = nuc['administrador']
    funciones = admin.get(NUC + 'funcionalidades/', {'tamano': 200}).data['results']
    assert any(f['codigo'] == 'reconocimiento_facial' for f in funciones), funciones
    r = admin.patch(NUC + 'funcionalidades/reconocimiento_facial/', {'activa': True, 'fase': 1}, format='json')
    assert r.status_code == 200 and r.data['activa'] is True and r.data['activada_por'] == admin_id and r.data['fase'] != 1, r.data
    _sql("select nucleo.exigir_funcion('reconocimiento_facial')")
    assert admin.patch(NUC + 'funcionalidades/reconocimiento_facial/', {'activa': False}, format='json').status_code == 200
    with pytest.raises(Exception, match='no est'), transaction.atomic():
        _sql("select nucleo.exigir_funcion('reconocimiento_facial')")
    operario, _ = nuc['operario_granja']
    assert operario.patch(NUC + 'funcionalidades/reconocimiento_facial/', {'activa': True}, format='json').status_code == 403
    assert admin.post(NUC + 'funcionalidades/', {}, format='json').status_code == 405


def test_nuc_06_consultar_auditoria_cambios_flujo_principal(nuc):
    """NUC-06 de punta a punta: el administrador cambia un parámetro y la auditoría de esa tabla y ese registro muestra quién
    lo hizo, con los datos antes y después. Nadie escribe la auditoría por la API (405) y el operario no la lee (403)."""
    admin, admin_id = nuc['administrador']
    r = admin.post(NUC + 'parametros/', {'clave': 'prb_nuc06', 'valor': '1', 'tipo_dato': 'entero', 'vigente_desde': '2026-01-01'},
                   format='json')
    hoy = str(_sql('select current_date')[0])
    cambios = admin.get(NUC + 'auditoria/', {'tabla': 'nucleo.parametro', 'registro': r.data['id'], 'desde': hoy, 'hasta': hoy}).data
    assert cambios['count'] == 1, cambios
    fila = cambios['results'][0]
    assert (fila['accion'], fila['usuario'], fila['datos_despues']['valor']) == ('crear', admin_id, '1'), fila
    assert admin.get(NUC + 'auditoria/', {'desde': 'ayer'}).status_code == 400
    assert admin.post(NUC + 'auditoria/', {'esquema_tabla': 'x', 'registro_id': 1, 'accion': 'crear'}, format='json').status_code == 405
    operario, _ = nuc['operario_granja']
    assert operario.get(NUC + 'auditoria/').status_code == 403


@pytest.mark.skip(reason='NUC-07: por construir')
def test_nuc_07_registrar_nota_voz_campo_confirmarla_flujo_principal():
    """NUC-07 · Registrar una nota de voz en campo y confirmarla"""


@pytest.mark.skip(reason='NUC-08: por construir')
def test_nuc_08_practicar_finca_aprendizaje_flujo_principal():
    """NUC-08 · Practicar en la finca de aprendizaje"""


@pytest.mark.skip(reason='NUC-10: por construir')
def test_nuc_10_administrar_llaves_api_b2b_webhooks_flujo_principal():
    """NUC-10 · Administrar llaves de API B2B y webhooks"""


def test_integraciones_y_outbox_cerrados(nuc):
    """Un operario no crea llaves de API ni webhooks, ni lee o escribe el outbox de eventos; nadie escribe el outbox ni la
    bitácora de sincronización por la API."""
    operario, _ = nuc['operario_granja']
    for ruta in ('llaves-api/', 'webhooks-suscripcion/', 'webhooks-entrega/', 'eventos-salida/'):
        assert operario.get(NUC + ruta).status_code == 403, ruta
        assert operario.post(NUC + ruta, {}, format='json').status_code == 403, ruta
    admin, _ = nuc['administrador']
    assert admin.get(NUC + 'eventos-salida/').status_code == 200
    assert admin.post(NUC + 'eventos-salida/', {}, format='json').status_code == 405
    assert operario.post(NUC + 'sincronizaciones/', {}, format='json').status_code == 405


CUADRADO = 'SRID=9377;POLYGON((4700000 1900000, 4700100 1900000, 4700100 1900100, 4700000 1900100, 4700000 1900000))'


def test_nuc_01_configurar_finca_zonas_mapa_flujo_principal(nuc):
    """NUC-01 de punta a punta: el administrador ajusta la vereda de la finca, crea el galpón con su polígono y un potrero
    sin polígono (2a); el mapa los recibe en GeoJSON. Un polígono que se cruza a sí mismo da 422 (4), el código repetido
    409 (4a) y la zona en desuso se desactiva (5a). El operario no configura (403)."""
    admin, _ = nuc['administrador']
    predio = admin.get(NUC + 'predios/').data['results'][0]['id']
    assert admin.patch(f'{NUC}predios/{predio}/', {'vereda': 'La Ceiba'}, format='json').data['vereda'] == 'La Ceiba'
    galpon = admin.post(NUC + 'zonas/', {'codigo': 'PRB-G1', 'nombre': 'Galpón 1', 'tipo_zona': 'galpon', 'geometria': CUADRADO},
                        format='json')
    assert galpon.status_code == 201, galpon.data
    potrero = admin.post(NUC + 'zonas/', {'codigo': 'PRB-P1', 'nombre': 'Potrero 1', 'tipo_zona': 'potrero'}, format='json').data['id']
    mapa = admin.get(NUC + 'zonas/', {'formato': 'geojson'}).data
    assert 'features' in mapa, mapa
    features = {f['properties']['codigo']: f for f in mapa['features']}
    assert mapa['type'] == 'FeatureCollection' and features['PRB-G1']['geometry']['type'] == 'Polygon'
    lon, lat = features['PRB-G1']['geometry']['coordinates'][0][0]
    assert -80 < lon < -66 and -5 < lat < 13, (lon, lat)  # quedó en grados, dentro de Colombia
    assert features['PRB-P1']['properties']['sin_geometria'] is True
    torcido = 'SRID=9377;POLYGON((4700000 1900000, 4700100 1900100, 4700100 1900000, 4700000 1900100, 4700000 1900000))'
    r = admin.post(NUC + 'zonas/', {'codigo': 'PRB-X', 'nombre': 'X', 'tipo_zona': 'otra', 'geometria': torcido}, format='json')
    assert r.status_code == 422 and 'no es v' in str(r.data), r.data
    assert admin.post(NUC + 'zonas/', {'codigo': 'PRB-G1', 'nombre': 'Otro', 'tipo_zona': 'galpon'}, format='json').status_code == 409
    assert admin.patch(f'{NUC}zonas/{potrero}/', {'activa': False}, format='json').data['activa'] is False
    operario, _ = nuc['operario_granja']
    assert operario.post(NUC + 'zonas/', {'codigo': 'PRB-O', 'nombre': 'O', 'tipo_zona': 'otra'}, format='json').status_code == 403
    assert operario.patch(f'{NUC}predios/{predio}/', {'vereda': 'X'}, format='json').status_code == 403


class _RedisCaido:
    """Redis que no responde (NUC-09 2a)."""

    def xadd(self, *args, **kwargs):
        raise redis.ConnectionError('Redis no responde')


class _RedisSano:
    def __init__(self):
        self.mensajes = []

    def xadd(self, stream, mensaje):
        self.mensajes.append((stream, mensaje))


def _evento(intentos=0):
    return _sql("insert into nucleo.evento_salida (tipo_evento, entidad, entidad_id, carga, intentos) "
                "values ('prueba.nuc09', 'nucleo.zona', 1, '{}', %s) returning id", intentos)[0]


def test_nuc_09_publicar_eventos_integracion_flujo_principal(nuc, monkeypatch):
    """NUC-09: la tarea entrega los pendientes a Redis Streams y los marca publicados. 2a: con Redis caído suman un
    intento y siguen pendientes; al quinto pasan a fallido y queda una alerta para el administrador."""
    predio = _sql('select nucleo.predio_actual()')[0]
    monkeypatch.setattr(tareas, '_fincas', lambda: [predio])
    caido, nuevo = _evento(intentos=4), _evento()
    monkeypatch.setattr(redis.Redis, 'from_url', staticmethod(lambda url: _RedisCaido()))
    tareas.publicar_eventos(limite=100000)
    assert _sql('select estado, intentos from nucleo.evento_salida where id = %s', caido) == ('fallido', 5)
    assert _sql('select estado, intentos from nucleo.evento_salida where id = %s', nuevo) == ('pendiente', 1)
    assert _sql("select count(*) from seguridad.alerta_seguridad where tipo = 'otro' and detalle->'eventos' @> to_jsonb(%s::bigint)",
                caido)[0] == 1
    sano = _RedisSano()
    monkeypatch.setattr(redis.Redis, 'from_url', staticmethod(lambda url: sano))
    tareas.publicar_eventos(limite=100000)
    assert _sql('select estado from nucleo.evento_salida where id = %s', nuevo) == ('publicado',)
    assert any(m['id'] == nuevo and m['tipo'] == 'prueba.nuc09' for _, m in sano.mensajes)
    assert _sql('select estado from nucleo.evento_salida where id = %s', caido) == ('fallido',)
