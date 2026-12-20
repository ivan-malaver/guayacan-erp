"""Pruebas de aceptación de los casos de uso de nucleo.

Cada función es la prueba del flujo principal de un caso de uso. Están marcadas con @pytest.mark.skip
(«saltar») porque el caso aún no está construido. Al construirlo:
1. Quite la línea @pytest.mark.skip.
2. Escriba la prueba del flujo principal y agregue una por cada flujo alterno de la especificación.
3. Corra pytest desde la carpeta backend (necesita la base cargada; ver INSTALAR.md)."""
import uuid

import pytest
import redis
from django.contrib.auth import get_user_model
from django.db import connection, transaction
from rest_framework.test import APIClient

from guayacan import tareas
from guayacan.autenticacion import emitir_tokens
from guayacan.contexto import Contexto, fijar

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


@pytest.fixture
def notas(nuc):
    """NUC-07: la función notas_voz encendida, un lote de gallinas y una nota del operario ya interpretada por el agente."""
    (admin, _), (operario, operario_id) = nuc['administrador'], nuc['operario_granja']
    _sql("update nucleo.funcionalidad set activa = true where codigo = 'notas_voz'")
    lote = _sql("insert into produccion.lote_animal (codigo, especie_id, zona_id, proposito, fecha_ingreso, cantidad_inicial, cantidad_actual) "
                "select 'PRB-NV-01', (select id from produccion.especie where codigo = 'gallina'), (select min(id) from nucleo.zona), "
                "'postura', '2026-11-01', 100, 100 returning id")[0]
    valores = {'lote_animal': lote, 'fecha': '2026-11-18', 'huevos_recogidos': 96, 'huevos_rotos': 3, 'registrado_por': operario_id}

    def grabar(cambios=None, con_propuesta=True):
        propuesta = {'tabla': 'produccion.registro_postura', 'valores': {**valores, **(cambios or {})}} if con_propuesta else None
        r = operario.post(f'{NUC}notas-voz/', {'audio_url': 'minio://notas/nv-1.m4a', 'duracion_seg': 6,
                                                'id_cliente': str(uuid.uuid4()), 'capturado_en': '2026-11-18T06:10:00-05:00'}, format='json')
        assert (r.status_code, r.data['estado'], r.data['usuario']) == (201, 'pendiente', operario_id), r.data
        r = admin.patch(f"{NUC}notas-voz/{r.data['id']}/", {'transcripcion': 'recogí 96 huevos en el galpón 1, 3 rotos',
                                                             'interpretacion': propuesta}, format='json')
        assert (r.status_code, r.data['estado']) == (200, 'interpretada'), r.data
        return r.data

    return admin, operario, valores, grabar


def _posturas(lote):
    return _sql('select count(*), max(huevos_recogidos) from produccion.registro_postura where lote_animal_id = %s', lote)


def test_nuc_07_registrar_nota_voz_campo_confirmarla_flujo_principal(notas):
    """NUC-07 de punta a punta: el operario graba, el agente interpreta y el operario confirma; la postura queda creada con
    el id_cliente de la nota y la nota confirmada ya no cambia (422)"""
    _, operario, valores, grabar = notas
    nota = grabar()
    r = operario.post(f"{NUC}notas-voz/{nota['id']}/confirmar/")
    assert (r.status_code, r.data['estado'], r.data['registro_tabla']) == (200, 'confirmada', 'produccion.registro_postura'), r.data
    assert _sql('select huevos_recogidos, huevos_rotos, id_cliente::text from produccion.registro_postura where id = %s',
                r.data['registro_id']) == (96, 3, nota['id_cliente'])
    r = operario.post(f"{NUC}notas-voz/{nota['id']}/confirmar/")
    assert (r.status_code, r.data['detalle']) == (422, 'La nota de voz ya está confirmada')
    assert _posturas(valores['lote_animal'])[0] == 1  # reintentar no duplica


def test_nuc_07_operario_corrige_antes_de_confirmar(notas):
    """Paso 4: el operario corrige lo que entendió el agente y se guarda lo corregido"""
    _, operario, valores, grabar = notas
    nota = grabar()
    r = operario.post(f"{NUC}notas-voz/{nota['id']}/confirmar/", {'valores': {**valores, 'huevos_recogidos': 98}}, format='json')
    assert r.status_code == 200, r.data
    assert _posturas(valores['lote_animal']) == (1, 98)
    assert r.data['interpretacion']['valores']['huevos_recogidos'] == 98


def test_nuc_07_sin_propuesta_no_se_confirma_y_se_descarta(notas):
    """3a: la nota sin propuesta queda interpretada y no se confirma (422); 4a: descartada no crea nada ni vuelve atrás"""
    _, operario, valores, grabar = notas
    nota = grabar(con_propuesta=False)
    r = operario.post(f"{NUC}notas-voz/{nota['id']}/confirmar/")
    assert (r.status_code, r.data['detalle']) == (422, 'La nota de voz no trae un registro propuesto: regístrelo a mano o descártela')
    r = operario.post(f"{NUC}notas-voz/{nota['id']}/descartar/")
    assert (r.status_code, r.data['estado']) == (200, 'descartada')
    assert operario.post(f"{NUC}notas-voz/{nota['id']}/confirmar/").status_code == 422
    assert _posturas(valores['lote_animal'])[0] == 0


def test_nuc_07_regla_de_la_tabla_destino_devuelve_la_nota(notas):
    """5a: más rotos que recogidos viola la regla de la postura: 422, no se crea nada y la nota sigue interpretada"""
    admin, operario, valores, grabar = notas
    nota = grabar({'huevos_rotos': 120})
    assert operario.post(f"{NUC}notas-voz/{nota['id']}/confirmar/").status_code == 422
    assert admin.get(f"{NUC}notas-voz/{nota['id']}/").data['estado'] == 'interpretada'
    assert _posturas(valores['lote_animal'])[0] == 0


def test_nuc_07_solo_quien_grabo_y_nunca_un_agente(notas, nuc):
    """Otro usuario no confirma la nota ajena (422); la base tampoco deja que un agente confirme; sin permiso: 403"""
    admin, _, _, grabar = notas
    nota = grabar()
    r = admin.post(f"{NUC}notas-voz/{nota['id']}/confirmar/")
    assert (r.status_code, r.data['detalle']) == (422, 'Solo quien grabó la nota de voz la confirma o la descarta')
    predio = _sql('select nucleo.predio_actual()')[0]
    fijar(Contexto(usuario_id=nuc['operario_granja'][1], predio_id=predio, agente_id=_sql('select min(id) from ia.agente')[0]))
    with pytest.raises(Exception, match='Un agente de IA no puede descartar una nota de voz'), transaction.atomic():
        _sql("update nucleo.nota_voz set estado = 'descartada' where id = %s", nota['id'])
    contador = APIClient()
    persona = _sql("insert into nucleo.usuario (nombre_completo, correo, contrasena_hash) values ('Contador NUC', 'contador-nuc@prueba.local', 'x') returning id")[0]
    _sql('insert into nucleo.usuario_rol (usuario_id, rol_id) values (%s, %s)', persona, _rol('contador'))
    contador.credentials(HTTP_AUTHORIZATION=f"Bearer {emitir_tokens(get_user_model().objects.get(pk=persona), predio)['acceso']}")
    assert contador.post(f'{NUC}notas-voz/', {'audio_url': 'minio://x.m4a'}, format='json').status_code == 403
    assert contador.patch(f"{NUC}notas-voz/{nota['id']}/", {'transcripcion': 'x'}, format='json').status_code == 403


def test_nuc_07_nota_grabada_sin_conexion_llega_por_la_sincronizacion(notas, nuc):
    """Pasos 1 y 2 (incluye NUC-05): la nota llega en el lote, queda pendiente y a nombre de quien sincroniza; el permiso
    de grabar vale también sin conexión"""
    _, operario, _, _ = notas
    registro = {'tabla': 'nucleo.nota_voz', 'id_cliente': str(uuid.uuid4()), 'capturado_en': '2026-11-18T06:10:00-05:00',
                'datos': {'audio_url': 'minio://notas/nv-2.m4a'}}
    r = operario.post('/api/v1/sincronizacion/lote/', {'registros': [registro]}, format='json')
    assert r.data['resultados'][0]['estado'] == 'creado', r.data
    assert _sql('select estado, usuario_id from nucleo.nota_voz where id = %s', r.data['resultados'][0]['id']) == ('pendiente', nuc['operario_granja'][1])
    persona = _sql("insert into nucleo.usuario (nombre_completo, correo, contrasena_hash) values ('Vendedor NUC', 'vendedor-nuc@prueba.local', 'x') returning id")[0]
    _sql('insert into nucleo.usuario_rol (usuario_id, rol_id) values (%s, %s)', persona, _rol('vendedor'))
    vendedor = APIClient()
    vendedor.credentials(HTTP_AUTHORIZATION=f"Bearer {emitir_tokens(get_user_model().objects.get(pk=persona), _sql('select nucleo.predio_actual()')[0])['acceso']}")
    r = vendedor.post('/api/v1/sincronizacion/lote/', {'registros': [{**registro, 'id_cliente': str(uuid.uuid4())}]}, format='json')
    assert r.data['resultados'][0] == {**r.data['resultados'][0], 'estado': 'rechazado', 'detalle': 'Necesita el permiso nucleo.registrar_nota_voz'}


def test_nuc_07_funcion_apagada_y_campos_fijos(nuc):
    """Precondición: con notas_voz apagada no se graba (422); de una nota solo cambian la transcripción y la propuesta"""
    (admin, _), (operario, _) = nuc['administrador'], nuc['operario_granja']
    _sql("update nucleo.funcionalidad set activa = false where codigo = 'notas_voz'")
    r = operario.post(f'{NUC}notas-voz/', {'audio_url': 'minio://x.m4a'}, format='json')
    assert (r.status_code, r.data['detalle']) == (422, 'La función notas_voz no está activa en esta finca')
    _sql("update nucleo.funcionalidad set activa = true where codigo = 'notas_voz'")
    nota = operario.post(f'{NUC}notas-voz/', {'audio_url': 'minio://x.m4a'}, format='json').data
    r = admin.patch(f"{NUC}notas-voz/{nota['id']}/", {'audio_url': 'minio://otro.m4a'}, format='json')
    assert (r.status_code, r.data['detalle']) == (422, 'De una nota de voz solo cambian la transcripción, la interpretación y su estado')


@pytest.fixture
def practica(nuc, en_finca):
    """NUC-08: la finca de práctica, un estudiante y un instructor con rol solo en ella, y una función para volver a la real."""
    real = _sql('select nucleo.predio_actual()')[0]
    finca = _sql("select f.predio_id from nucleo.usuario u cross join lateral nucleo.predios_del_usuario(u.id) f "
                 "where u.correo = 'admin@guayacan.local' and f.es_practica")[0]
    en_finca(predio=finca, usuario=nuc['administrador'][1])
    clientes = {}
    for rol in ('estudiante', 'instructor'):
        persona = _sql("insert into nucleo.usuario (nombre_completo, correo, contrasena_hash) values ('Práctica NUC', %s, 'x') returning id",
                       f'{rol}-practica@prueba.local')[0]
        _sql('insert into nucleo.usuario_rol (usuario_id, rol_id) values (%s, %s)', persona, _rol(rol))
        c = APIClient()
        c.credentials(HTTP_AUTHORIZATION=f"Bearer {emitir_tokens(get_user_model().objects.get(pk=persona), finca)['acceso']}")
        clientes[rol] = c
    return finca, clientes, lambda: en_finca(predio=real, usuario=nuc['administrador'][1])


def test_nuc_08_practicar_finca_aprendizaje_flujo_principal(practica, nuc):
    """NUC-08 de punta a punta: el estudiante ve solo la finca de práctica (marcada para la franja de aviso); lo que se
    registra en ella no aparece en la real; el instructor revisa la auditoría de la práctica y el estudiante no"""
    finca, c, volver = practica
    r = c['estudiante'].get('/api/v1/nucleo/mis-fincas/')
    assert [(f['predio_id'], f['rol'], f['es_practica']) for f in r.data] == [(finca, 'estudiante', True)]
    fijar(Contexto(usuario_id=nuc['administrador'][1], predio_id=finca))
    _sql("insert into nucleo.zona (codigo, nombre, tipo_zona) values ('PRB-PRACTICA', 'Galpón de práctica', 'galpon')")
    r = c['instructor'].get('/api/v1/nucleo/auditoria/', {'tabla': 'nucleo.zona'})
    assert r.status_code == 200, r.data
    assert c['estudiante'].get('/api/v1/nucleo/auditoria/').status_code == 403
    assert c['estudiante'].get('/api/v1/nucleo/zonas/', {'codigo': 'PRB-PRACTICA'}).status_code == 200
    volver()
    assert _sql("select count(*) from nucleo.zona where codigo = 'PRB-PRACTICA'")[0] == 0  # la finca real no la ve


def test_nuc_08_sin_rol_o_con_modo_aprendiz_apagado_no_entra(practica, nuc):
    """1a: el operario sin rol en la finca de práctica no la ve ni entra con X-Predio (403); con modo_aprendiz apagado en
    ella tampoco la ve ni entra el estudiante"""
    finca, c, _ = practica
    operario = nuc['operario_granja'][0]
    assert all(not f['es_practica'] for f in operario.get('/api/v1/nucleo/mis-fincas/').data)
    assert operario.get('/api/v1/nucleo/zonas/', HTTP_X_PREDIO=str(finca)).status_code == 403
    fijar(Contexto(usuario_id=nuc['administrador'][1], predio_id=finca))  # cada petición fija la finca de quien la hace
    _sql("update nucleo.funcionalidad set activa = false where codigo = 'modo_aprendiz'")
    for ruta in ('/api/v1/nucleo/mis-fincas/', '/api/v1/nucleo/zonas/'):  # su token apunta a la práctica, ya cerrada
        r = c['estudiante'].get(ruta)
        assert (r.status_code, r.json()['codigo']) == (403, 'finca_no_permitida')


B2B = '/api/b2b/v1/'


@pytest.fixture
def b2b(nuc):
    """NUC-10: api_b2b y webhooks_salientes encendidos, un hotel que es cliente y la función para crearle una llave."""
    admin, _ = nuc['administrador']
    _sql("update nucleo.funcionalidad set activa = true where codigo in ('api_b2b', 'webhooks_salientes')")
    hotel = _sql("insert into terceros.tercero (tipo_persona, razon_social) values ('juridica', 'Hotel de prueba B2B') returning id")[0]
    _sql("insert into terceros.cliente (tercero_id, segmento) values (%s, 'hotel')", hotel)

    def llave(alcances=('catalogo:leer', 'pedidos:crear'), tercero=hotel):
        return admin.post(f'{NUC}llaves-api/', {'tercero': tercero, 'nombre': 'Sistema del hotel', 'alcances': list(alcances),
                                                 'vence_en': '2099-01-01', 'activa': True}, format='json')

    return admin, hotel, llave


def _cliente_b2b(llave, ip='10.9.9.9'):
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f'Llave {llave}', REMOTE_ADDR=ip)
    return c


def test_nuc_10_administrar_llaves_api_b2b_webhooks_flujo_principal(b2b):
    """NUC-10 de punta a punta: el administrador crea la llave y la ve completa una sola vez (la base guarda la huella);
    el sistema del hotel consulta el catálogo con sus precios y su pedido entra en borrador para el vendedor"""
    admin, hotel, llave = b2b
    r = llave()
    assert r.status_code == 201, r.data
    assert r.data['llave'].startswith(r.data['prefijo'] + '.') and 'hash_llave' not in r.data
    assert _sql('select hash_llave from nucleo.llave_api where id = %s', r.data['id'])[0] != r.data['llave']
    assert 'llave' not in admin.get(f"{NUC}llaves-api/{r.data['id']}/").data  # no se vuelve a mostrar
    cliente = _cliente_b2b(r.data['llave'])
    catalogo = cliente.get(B2B + 'catalogo/')
    assert catalogo.status_code == 200, catalogo.data
    assert {'sku': 'HUE-AA-30', 'precio': 19500} in [{'sku': p['sku'], 'precio': int(p['precio_unitario'])} for p in catalogo.data]
    p = cliente.post(B2B + 'pedidos/', {'lineas': [{'sku': 'HUE-AA-30', 'cantidad': 10}], 'direccion_entrega': 'Hotel, recepción'}, format='json')
    assert (p.status_code, p.data['estado']) == (201, 'borrador'), p.data
    assert _sql('select c.tercero_id, p.canal, (select count(*) from comercial.pedido_detalle d where d.pedido_id = p.id) '
                'from comercial.pedido p join terceros.cliente c on c.id = p.cliente_id where p.numero = %s', p.data['numero']) == (hotel, 'web', 1)


def test_nuc_10_solo_un_cliente_y_alcances(b2b, nuc):
    """1a: solo un cliente tiene llave (422); la llave sin pedidos:crear no pide (403); un producto que no existe: 400;
    el operario no crea llaves (403)"""
    admin, _, llave = b2b
    proveedor = _sql("insert into terceros.tercero (tipo_persona, razon_social) values ('juridica', 'Proveedor sin llave') returning id")[0]
    r = llave(tercero=proveedor)
    assert (r.status_code, r.data['detalle']) == (422, 'Solo un cliente tiene llave de la API B2B')
    solo_catalogo = _cliente_b2b(llave(alcances=('catalogo:leer',)).data['llave'])
    assert solo_catalogo.get(B2B + 'catalogo/').status_code == 200
    assert solo_catalogo.post(B2B + 'pedidos/', {'lineas': [{'sku': 'HUE-AA-30', 'cantidad': 1}]}, format='json').status_code == 403
    completa = _cliente_b2b(llave().data['llave'])
    assert completa.post(B2B + 'pedidos/', {'lineas': [{'sku': 'NO-EXISTE', 'cantidad': 1}]}, format='json').status_code == 400
    assert nuc['operario_granja'][0].post(f'{NUC}llaves-api/', {}, format='json').status_code == 403


def test_nuc_10_llave_revocada_falsa_o_senuelo(b2b):
    """3a: sin llave, con una falsa o revocada: 401. 3b: la llave señuelo no entra, bloquea la IP y alerta (se guarda aunque
    la respuesta sea 401); desde esa IP ni la llave buena entra. Apagada api_b2b, ninguna llave sirve"""
    admin, _, llave = b2b
    r = llave().data
    assert APIClient().get(B2B + 'catalogo/').status_code == 401
    assert _cliente_b2b(r['prefijo'] + '.falsa').get(B2B + 'catalogo/').status_code == 401
    assert admin.patch(f"{NUC}llaves-api/{r['id']}/", {'activa': False}, format='json').status_code == 200
    assert _cliente_b2b(r['llave']).get(B2B + 'catalogo/').status_code == 401
    buena = llave().data['llave']
    _sql("insert into seguridad.senuelo (tipo, valor) values ('llave_api', 'gyc_cebo9999')")
    assert _cliente_b2b('gyc_cebo9999.x', ip='45.9.9.9').get(B2B + 'catalogo/').status_code == 401
    assert _sql("select count(*) from seguridad.bloqueo where ip = '45.9.9.9'::cidr")[0] == 1
    assert _sql("select count(*) from seguridad.alerta_seguridad where tipo = 'senuelo' and ip = '45.9.9.9'")[0] == 1
    assert _cliente_b2b(buena, ip='45.9.9.9').get(B2B + 'catalogo/').status_code == 401
    assert _cliente_b2b(buena).get(B2B + 'catalogo/').status_code == 200
    _sql("update nucleo.funcionalidad set activa = false where codigo = 'api_b2b'")
    assert _cliente_b2b(buena).get(B2B + 'catalogo/').status_code == 401


def test_nuc_10_webhooks_firmados_con_reintentos(b2b, monkeypatch):
    """4b: cada evento suscrito se entrega firmado con el secreto del suscriptor; si falla se reintenta más tarde y tras el
    último intento queda fallido y suma un fallo a la suscripción"""
    admin, _, _ = b2b
    monkeypatch.setenv('WH_PRUEBA', 's3cr3t')
    r = admin.post(f'{NUC}webhooks-suscripcion/', {'nombre': 'Logística', 'url': 'https://logistica.prueba/h', 'eventos': ['prueba.webhook'],
                                                   'secreto_ref': 'WH_PRUEBA', 'activa': True}, format='json')
    assert r.status_code == 201, r.data
    suscripcion = r.data['id']
    predio = _sql('select nucleo.predio_actual()')[0]
    _sql("insert into nucleo.evento_salida (tipo_evento, entidad, entidad_id, carga) values ('prueba.webhook', 'comercial.pedido', 1, '{\"n\": 1}')")
    enviados = []
    monkeypatch.setattr(tareas, 'enviar_webhook', lambda url, cuerpo, firma: enviados.append((url, cuerpo, firma)) or 200)
    tareas._entregar_webhooks_finca(predio, 50)
    url, cuerpo, firma = enviados[0]
    assert url == 'https://logistica.prueba/h' and firma == tareas.firmar_webhook('s3cr3t', cuerpo)
    assert _sql('select estado, intentos from nucleo.webhook_entrega where suscripcion_id = %s', suscripcion) == ('entregado', 1)
    _sql("insert into nucleo.evento_salida (tipo_evento, entidad, entidad_id, carga) values ('prueba.webhook', 'comercial.pedido', 2, '{}')")
    monkeypatch.setattr(tareas, 'enviar_webhook', lambda url, cuerpo, firma: 503)
    tareas._entregar_webhooks_finca(predio, 50)
    fila = "select estado, intentos, codigo_respuesta, proximo_intento > now() from nucleo.webhook_entrega where suscripcion_id = %s and estado <> 'entregado'"
    assert _sql(fila, suscripcion) == ('pendiente', 1, 503, True)
    _sql("update nucleo.webhook_entrega set intentos = %s, proximo_intento = now() - interval '1 minute' where estado = 'pendiente'", tareas.INTENTOS_WEBHOOK - 1)
    tareas._entregar_webhooks_finca(predio, 50)
    assert _sql(fila, suscripcion)[:2] == ('fallido', tareas.INTENTOS_WEBHOOK)
    assert _sql('select fallos_seguidos from nucleo.webhook_suscripcion where id = %s', suscripcion)[0] == 1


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
