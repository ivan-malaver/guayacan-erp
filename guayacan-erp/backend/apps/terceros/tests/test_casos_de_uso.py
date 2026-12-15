"""Pruebas de aceptación de los casos de uso de terceros.

Cada función es la prueba del flujo principal de un caso de uso. Están marcadas con @pytest.mark.skip
(«saltar») porque el caso aún no está construido. Al construirlo:
1. Quite la línea @pytest.mark.skip.
2. Escriba la prueba del flujo principal y agregue una por cada flujo alterno de la especificación.
3. Corra pytest desde la carpeta backend (necesita la base cargada; ver INSTALAR.md)."""
import pytest
from django.contrib.auth import get_user_model
from django.db import connection, transaction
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


CONSENTIMIENTOS = '/api/v1/terceros/consentimientos/'


def test_ter_02_registrar_revocar_autorizacion_datos_flujo_principal(ter):
    """TER-02 de punta a punta: el vendedor registra que Rosa autoriza atención de pedidos y publicidad (una por finalidad,
    con versión, medio y fecha). Rosa revoca la publicidad: deja de estar vigente desde ese momento, la de pedidos sigue
    y se avisa a los agentes. No se revoca dos veces, no se edita ni se borra: se registra una nueva."""
    vendedor = ter['vendedor']
    rosa = vendedor.post(TERCEROS, {'tipo_persona': 'natural', 'nombres': 'Rosa'}, format='json').data['id']
    ids = {}
    for finalidad in ('atencion_pedidos', 'publicidad'):
        r = vendedor.post(CONSENTIMIENTOS, {'tercero': rosa, 'finalidad': finalidad, 'version_politica': '2026-1', 'otorgado': True,
                                            'medio': 'whatsapp', 'otorgado_en': '2026-12-01T10:00:00-05:00'}, format='json')
        assert r.status_code == 201, r.data
        ids[finalidad] = r.data['id']
    r = vendedor.post(f"{CONSENTIMIENTOS}{ids['publicidad']}/revocar/")
    assert r.status_code == 200 and r.data['revocado_en'], r.data
    vigentes = _sql("select array_agg(finalidad order by finalidad) from terceros.consentimiento_datos "
                    "where tercero_id = %s and otorgado and revocado_en is null", rosa)[0]
    assert vigentes == ['atencion_pedidos']
    assert _sql("select count(*) from nucleo.evento_salida where tipo_evento = 'terceros.consentimiento_revocado' "
                "and entidad_id = %s", ids['publicidad'])[0] == 1
    r = vendedor.post(f"{CONSENTIMIENTOS}{ids['publicidad']}/revocar/")
    assert r.status_code == 422 and 'ya fue revocada' in str(r.data), r.data
    assert vendedor.patch(f"{CONSENTIMIENTOS}{ids['atencion_pedidos']}/", {'otorgado': False}, format='json').status_code == 405
    for consulta, mensaje in (("update terceros.consentimiento_datos set version_politica = 'x' where id = %s", 'no se edita'),
                              ('delete from terceros.consentimiento_datos where id = %s', 'no se borra')):
        with pytest.raises(Exception, match=mensaje), transaction.atomic():
            _sql(consulta, ids['atencion_pedidos'])


def test_ter_02_sin_permiso_403(ter):
    """El operario no registra ni revoca autorizaciones (403)."""
    operario = ter['operario_granja']
    tercero = _sql("insert into terceros.tercero (tipo_persona, nombres) values ('natural', 'Luis') returning id")[0]
    consentimiento = _sql("insert into terceros.consentimiento_datos (tercero_id, finalidad, version_politica, otorgado, medio, otorgado_en) "
                          "values (%s, 'publicidad', 'v1', true, 'web', now()) returning id", tercero)[0]
    assert operario.post(CONSENTIMIENTOS, {}, format='json').status_code == 403
    assert operario.post(f'{CONSENTIMIENTOS}{consentimiento}/revocar/').status_code == 403


SOLICITUDES = '/api/v1/terceros/solicitudes-titular/'


def _titular(nombre, documento):
    """Persona natural con autorización de publicidad vigente y contacto."""
    tercero = _sql("insert into terceros.tercero (tipo_persona, tipo_documento, numero_documento, nombres) "
                   "values ('natural', 'CC', %s, %s) returning id", documento, nombre)[0]
    _sql("insert into terceros.consentimiento_datos (tercero_id, finalidad, version_politica, otorgado, medio, otorgado_en) "
         "values (%s, 'publicidad', 'v1', true, 'web', now())", tercero)
    _sql("update terceros.tercero set correo = 'titular@prueba.test', telefono = '3001112233' where id = %s", tercero)
    return tercero


def test_ter_03_atender_solicitud_titular_datos_flujo_principal(ter):
    """TER-03 de punta a punta: Rosa pide suprimir sus datos. El administrador registra la solicitud (15 días hábiles),
    genera el informe, la anonimiza (sin facturas, nómina ni contabilidad no se conserva nada), avisa a los agentes para
    MongoDB (3b) y cierra con la respuesta. Cerrada no se cierra otra vez."""
    admin = ter['administrador']
    rosa = _titular('Rosa', '1085000333')
    r = admin.post(SOLICITUDES, {'tercero': rosa, 'tipo': 'supresion', 'detalle': 'Borren mis datos', 'recibida_en': '2026-12-04'},
                   format='json')
    assert r.status_code == 201 and r.data['vence_en'] == '2026-12-25', r.data  # 15 días hábiles desde el viernes 4
    solicitud = r.data['id']
    informe = admin.get(f'{TERCEROS}{rosa}/datos-personales/').data
    assert informe['tercero']['correo'] == 'titular@prueba.test' and len(informe['autorizaciones']) == 1, informe
    assert informe['registros'] == {'terceros.consentimiento_datos.tercero_id': 1,
                                    'terceros.solicitud_titular.tercero_id': 1}, informe['registros']
    r = admin.post(f'{TERCEROS}{rosa}/anonimizar/')
    assert r.status_code == 200 and 'no hay registros' in r.data['explicacion'], r.data
    assert _sql('select nombres, numero_documento, correo, telefono from terceros.tercero where id = %s', rosa) == \
        ('Titular anonimizado', None, None, None)
    assert _sql('select count(*) from terceros.consentimiento_datos where tercero_id = %s and revocado_en is null', rosa)[0] == 0
    assert _sql("select count(*) from nucleo.evento_salida where tipo_evento = 'terceros.tercero_anonimizado' and entidad_id = %s",
                rosa)[0] == 1
    r = admin.post(f'{SOLICITUDES}{solicitud}/cerrar/', {'respuesta': r.data['explicacion']}, format='json')
    assert r.status_code == 200 and r.data['cerrada_en'] and r.data['atendida_por'], r.data
    r = admin.post(f'{SOLICITUDES}{solicitud}/cerrar/', {'respuesta': 'otra'}, format='json')
    assert r.status_code == 422 and 'ya est' in str(r.data), r.data


def test_ter_03_con_registros_legales_conserva_nombre_y_documento(ter):
    """3a: Luis aparece en un asiento contable; se borra su contacto y se revocan sus autorizaciones, pero su nombre y
    documento se conservan y la respuesta explica por qué."""
    admin = ter['administrador']
    luis = _titular('Luis', '1085000444')
    comprobante = _sql("insert into finanzas.comprobante (tipo, numero, fecha, descripcion) "
                       "values ('nota_contable', 'TER03-1', current_date, 'Prueba') returning id")[0]
    _sql('insert into finanzas.movimiento_contable (comprobante_id, cuenta_id, tercero_id, debito) '
         'select %s, id, %s, 1000 from finanzas.cuenta_contable where acepta_movimiento limit 1', comprobante, luis)
    admin.post(SOLICITUDES, {'tercero': luis, 'tipo': 'supresion', 'detalle': 'Borren mis datos'}, format='json')
    r = admin.post(f'{TERCEROS}{luis}/anonimizar/')
    assert r.status_code == 200 and 'obliga a guardar' in r.data['explicacion'], r.data
    assert _sql('select nombres, numero_documento, correo from terceros.tercero where id = %s', luis) == ('Luis', '1085000444', None)


def test_ter_03_estados_invalidos_422(ter):
    """Sin solicitud de supresión abierta no se anonimiza; cerrar sin respuesta da 422; la solicitud no se edita (405)."""
    admin = ter['administrador']
    ana = _titular('Ana', '1085000555')
    r = admin.post(f'{TERCEROS}{ana}/anonimizar/')
    assert r.status_code == 422 and 'supresi' in str(r.data), r.data
    solicitud = admin.post(SOLICITUDES, {'tercero': ana, 'tipo': 'consulta', 'detalle': 'Qué datos tienen'}, format='json').data['id']
    r = admin.post(f'{SOLICITUDES}{solicitud}/cerrar/', {}, format='json')
    assert r.status_code == 422 and 'respuesta' in str(r.data), r.data
    assert admin.patch(f'{SOLICITUDES}{solicitud}/', {'detalle': 'x'}, format='json').status_code == 405


def test_ter_03_sin_permiso_403(ter):
    """Solo el administrador atiende al titular: el vendedor no ve el informe, no registra solicitudes ni anonimiza."""
    vendedor = ter['vendedor']
    tercero = _titular('Pedro', '1085000666')
    assert vendedor.get(f'{TERCEROS}{tercero}/datos-personales/').status_code == 403
    assert vendedor.get(SOLICITUDES).status_code == 403
    assert vendedor.post(f'{TERCEROS}{tercero}/anonimizar/').status_code == 403


def test_ter_04_gestionar_clientes_proveedores_empleados_flujo_principal(ter):
    """TER-04 de punta a punta: la misma persona queda como cliente (vendedor), proveedor (contador) y empleada a jornal
    (contador); cada rol la marca en su ficha. 3a: con fecha de retiro deja de estar disponible desde el día siguiente."""
    vendedor, contador = ter['vendedor'], ter['contador']
    marta = vendedor.post(TERCEROS, {'tipo_persona': 'natural', 'tipo_documento': 'CC', 'numero_documento': '1085000777',
                                     'nombres': 'Marta'}, format='json').data['id']
    r = vendedor.post('/api/v1/terceros/clientes/', {'tercero': marta, 'segmento': 'hogar'}, format='json')
    assert r.status_code == 201, r.data
    r = contador.post('/api/v1/terceros/proveedores/', {'tercero': marta, 'categoria': 'semillas'}, format='json')
    assert r.status_code == 201, r.data
    r = contador.post('/api/v1/terceros/empleados/', {'tercero': marta, 'cargo': 'Operaria', 'tipo_vinculacion': 'jornal',
                                                      'forma_pago': 'jornal', 'valor_jornal': '60000', 'fecha_ingreso': '2026-11-01'},
                      format='json')
    assert r.status_code == 201, r.data
    empleado = r.data['id']
    assert _sql('select es_cliente, es_proveedor, es_empleado from terceros.tercero where id = %s', marta) == (True, True, True)
    assert contador.patch(f'/api/v1/terceros/empleados/{empleado}/', {'fecha_retiro': '2026-12-10'}, format='json').status_code == 200
    assert _sql("select personal.empleado_disponible(%s, '2026-12-10'), personal.empleado_disponible(%s, '2026-12-11')",
                empleado, empleado) == (True, False)


def test_ter_04_sin_permiso_403(ter):
    """El vendedor registra clientes pero no empleados (salario); el operario no registra ninguno (403)."""
    tercero = _sql("insert into terceros.tercero (tipo_persona, nombres) values ('natural', 'Juan') returning id")[0]
    empleado = {'tercero': tercero, 'cargo': 'Operario', 'tipo_vinculacion': 'jornal', 'fecha_ingreso': '2026-11-01'}
    assert ter['vendedor'].post('/api/v1/terceros/empleados/', empleado, format='json').status_code == 403
    assert ter['operario_granja'].post('/api/v1/terceros/clientes/', {'tercero': tercero, 'segmento': 'hogar'},
                                       format='json').status_code == 403
    assert ter['operario_granja'].get('/api/v1/terceros/empleados/').status_code == 200
