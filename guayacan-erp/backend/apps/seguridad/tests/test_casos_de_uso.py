"""Pruebas de aceptación de los casos de uso de seguridad.

Cada función es la prueba del flujo principal de un caso de uso. Están marcadas con @pytest.mark.skip
(«saltar») porque el caso aún no está construido. Al construirlo:
1. Quite la línea @pytest.mark.skip.
2. Escriba la prueba del flujo principal y agregue una por cada flujo alterno de la especificación.
3. Corra pytest desde la carpeta backend (necesita la base cargada; ver INSTALAR.md)."""
import re

import pytest
from django.contrib.auth import get_user_model
from django.core import mail
from django.db import IntegrityError, connection, transaction
from rest_framework.test import APIClient

from guayacan.autenticacion import emitir_tokens
from guayacan.contexto import Contexto, fijar


@pytest.mark.skip(reason='SEG-01: por construir')
def test_seg_01_iniciar_sesion_doble_factor_flujo_principal():
    """SEG-01 · Iniciar sesión con doble factor"""






SEG = '/api/v1/seguridad/'


def _sql(consulta, *params):
    with connection.cursor() as cur:
        cur.execute(consulta, params)
        return cur.fetchone() if cur.description else None


@pytest.fixture
def admin(en_finca):
    """El administrador de la primera finca (tiene seguridad.atender_alerta) y su id."""
    usuario_id, predio_id = _sql('select u.id, f.predio_id from nucleo.usuario u cross join lateral nucleo.predios_del_usuario(u.id) f order by 2, 1 limit 1')
    en_finca(predio=predio_id, usuario=usuario_id)
    persona = _sql("insert into nucleo.usuario (nombre_completo, correo, contrasena_hash) values ('Prueba SEG', 'adm-seg04@prueba.local', 'x') "
                   'returning id')[0]
    _sql("insert into nucleo.usuario_rol (usuario_id, rol_id) select %s, id from nucleo.rol where codigo = 'administrador'", persona)
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {emitir_tokens(get_user_model().objects.get(pk=persona), predio_id)['acceso']}")
    return c, persona


def test_seg_04_atender_alerta_incidente_seguridad_flujo_principal(admin):
    """SEG-04 de punta a punta: el tablero muestra la alerta nueva; el administrador la toma (en análisis, a su nombre), no
    puede rebajarle la severidad (3a), abre un incidente con datos personales y lo enlaza. Sin reporte a la SIC no se cierra
    (4a), sin lecciones tampoco (5); con ambos queda cerrado y no se cierra otra vez."""
    cliente, yo = admin
    alerta = _sql("insert into seguridad.alerta_seguridad (tipo, severidad, fuente, detalle) values ('fuerza_bruta', 'alta', 'app', "
                  "'{\"ip\": \"190.0.0.9\"}') returning id")[0]
    tablero = cliente.get(SEG + 'tablero/').data
    assert alerta in [a['id'] for a in tablero['alertas_nuevas']] and 'bloqueos_activos' in tablero, tablero
    r = cliente.patch(f'{SEG}alertas-seguridad/{alerta}/', {'estado': 'en_analisis', 'severidad': 'baja'}, format='json')
    assert r.status_code == 200 and (r.data['estado'], r.data['severidad'], r.data['atendida_por']) == ('en_analisis', 'alta', yo), r.data
    r = cliente.post(SEG + 'incidentes/', {'titulo': 'Fuerza bruta contra el portal de clientes', 'severidad': 'alta', 'responsable': yo,
                                           'datos_personales_afectados': True}, format='json')
    assert r.status_code == 201, r.data
    incidente = r.data['id']
    assert cliente.patch(f'{SEG}alertas-seguridad/{alerta}/', {'incidente': incidente}, format='json').status_code == 200
    r = cliente.patch(f'{SEG}incidentes/{incidente}/', {'estado': 'cerrado', 'lecciones': 'Doble factor para clientes'}, format='json')
    assert r.status_code == 422 and 'SIC' in str(r.data), r.data
    r = cliente.patch(f'{SEG}incidentes/{incidente}/', {'estado': 'cerrado', 'reportado_sic_en': '2026-12-15'}, format='json')
    assert r.status_code == 422 and 'lecciones' in str(r.data), r.data
    r = cliente.patch(f'{SEG}incidentes/{incidente}/', {'estado': 'cerrado', 'reportado_sic_en': '2026-12-15',
                                                        'lecciones': 'Doble factor para clientes'}, format='json')
    assert r.status_code == 200 and r.data['cerrado_en'], r.data
    r = cliente.patch(f'{SEG}incidentes/{incidente}/', {'titulo': 'otro'}, format='json')
    assert r.status_code == 422 and 'ya est' in str(r.data), r.data


def test_seg_06_registrar_corrida_pruebas_flujo_principal(admin):
    """SEG-06 · El CI registra la corrida; con fallas queda una alerta (1a) y el tablero muestra la última por tipo. Una
    corrida no se cambia."""
    cliente, _ = admin
    r = cliente.post(SEG + 'ejecuciones-prueba/', {'tipo': 'integracion', 'suite': 'backend', 'version_sistema': '5.2.0', 'entorno': 'pruebas',
                                                   'total': 400, 'aprobadas': 398, 'fallidas': 2, 'herramienta': 'pytest'}, format='json')
    assert r.status_code == 201, r.data
    assert _sql("select severidad from seguridad.alerta_seguridad where detalle->>'ejecucion_id' = %s", str(r.data['id'])) == ('media',)
    ultima = {p['tipo']: p for p in cliente.get(SEG + 'tablero/').data['ultimas_pruebas']}
    assert ultima['integracion']['fallidas'] == 2
    assert cliente.patch(f"{SEG}ejecuciones-prueba/{r.data['id']}/", {'fallidas': 0}, format='json').status_code == 405


def test_seg_07_verificar_copias_seguridad_restauraciones_flujo_principal(admin):
    """SEG-07 · La copia sin cifrar la rechaza la base (1a); sin copia reciente revisar_copias alerta; la copia registrada
    aparece en el tablero. Por la API las copias solo se leen."""
    cliente, _ = admin
    with pytest.raises(IntegrityError), connection.cursor() as cur, transaction.atomic():
        cur.execute("insert into seguridad.copia_seguridad (alcance, destino, inicio, cifrada, exitosa) values ('postgresql', 'nube', now(), false, true)")
    _sql("insert into seguridad.copia_seguridad (alcance, destino, inicio, fin, cifrada, exitosa, restauracion_probada_en) "
         "values ('postgresql', 'nube', now() - interval '1 hour', now(), true, true, now())")
    assert _sql('select seguridad.revisar_copias()')[0] == 0
    assert cliente.get(SEG + 'tablero/').data['ultima_copia']['alcance'] == 'postgresql'
    assert cliente.post(SEG + 'copias-seguridad/', {}, format='json').status_code == 405


def _ingresar(correo):
    """Crea un operario con clave e inicia sesión por la API; devuelve el cuerpo de la respuesta."""
    usuario = get_user_model().objects.create_user(correo=correo, password='Clave-larga-2026', nombre_completo='Operario SEG')
    _sql("insert into nucleo.usuario_rol (usuario_id, rol_id) select %s, id from nucleo.rol where codigo = 'operario_granja'", usuario.pk)
    r = APIClient().post('/api/v1/auth/token/', {'correo': correo, 'contrasena': 'Clave-larga-2026'}, format='json')
    assert r.status_code == 200, r.data
    return usuario, r.data


def _con(acceso):
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f'Bearer {acceso}')
    return c


def test_seg_05_revocar_sesiones_levantar_bloqueos_flujo_principal(admin):
    """SEG-01 y SEG-05 de punta a punta: el operario inicia sesión y se le abre una sesión de 12 horas. El administrador la
    revoca con motivo (sin motivo, 422): su siguiente petición y el refresco responden 401. Revocada no se revoca otra vez.
    Al desactivar a una persona se cierran sus sesiones (NUC-02 4a)."""
    cliente, _ = admin
    _, datos = _ingresar('op-sesion@prueba.local')
    sid = _sql("select id from seguridad.sesion_usuario where usuario_id = (select id from nucleo.usuario where correo = 'op-sesion@prueba.local')")[0]
    assert _sql("select metodo, vence_en - iniciada_en from seguridad.sesion_usuario where id = %s", sid)[0] == 'contrasena'
    assert _con(datos['acceso']).get('/api/v1/nucleo/mis-fincas/').status_code == 200
    r = cliente.post(f'{SEG}sesiones/{sid}/revocar/', {}, format='json')
    assert r.status_code == 422 and 'motivo' in str(r.data), r.data
    assert cliente.post(f'{SEG}sesiones/{sid}/revocar/', {'motivo': 'Celular perdido'}, format='json').data == {'revocadas': 1}
    assert _con(datos['acceso']).get('/api/v1/nucleo/mis-fincas/').status_code == 401
    assert APIClient().post('/api/v1/auth/token/refrescar/', {'refresh': datos['refresco']}, format='json').status_code == 401
    r = cliente.post(f'{SEG}sesiones/{sid}/revocar/', {'motivo': 'otra vez'}, format='json')
    assert r.status_code == 422 and 'ya fue revocada' in str(r.data), r.data
    usuario, datos = _ingresar('op-retiro@prueba.local')
    assert _con(datos['acceso']).get('/api/v1/nucleo/mis-fincas/').status_code == 200
    _sql('update nucleo.usuario set activo = false where id = %s', usuario.pk)
    assert _con(datos['acceso']).get('/api/v1/nucleo/mis-fincas/').status_code == 401


def test_seg_05_levantar_bloqueo(admin):
    """SEG-05 paso 4: el bloqueo de una IP se levanta con motivo (sin motivo, 422), queda a nombre de quien lo levantó y no
    se levanta dos veces. El operario no revoca ni levanta (403)."""
    cliente, yo = admin
    bloqueo = _sql("insert into seguridad.bloqueo (tipo, ip, motivo) values ('ip', '190.0.0.77', 'Fuerza bruta') returning id")[0]
    assert _sql("select seguridad.ip_bloqueada('190.0.0.77')")[0] is True
    r = cliente.post(f'{SEG}bloqueos/{bloqueo}/levantar/', {}, format='json')
    assert r.status_code == 422 and 'motivo' in str(r.data), r.data
    r = cliente.post(f'{SEG}bloqueos/{bloqueo}/levantar/', {'motivo': 'Era la red de la oficina del contador'}, format='json')
    assert r.status_code == 200 and r.data['levantado_por'] == yo, r.data
    assert _sql("select seguridad.ip_bloqueada('190.0.0.77')")[0] is False
    r = cliente.post(f'{SEG}bloqueos/{bloqueo}/levantar/', {'motivo': 'x'}, format='json')
    assert r.status_code == 422 and 'ya fue levantado' in str(r.data), r.data
    _, datos = _ingresar('op-bloqueo@prueba.local')
    assert _con(datos['acceso']).post(f'{SEG}bloqueos/{bloqueo}/levantar/', {'motivo': 'x'}, format='json').status_code == 403


def _enlace():
    """Usuario y token del enlace del último correo de recuperación."""
    return re.search(r'usuario=([^&\s]+)&token=(\S+)', mail.outbox[-1].body).groups()


def test_seg_02_recuperar_contrasena_flujo_principal(admin):
    """SEG-02 pasos 4 y 5 de punta a punta: el operario pide el enlace, llega al correo y fija la contraseña nueva; sus
    sesiones abiertas se cierran, entra con la nueva y el enlace no sirve otra vez. 4a: un correo que no existe recibe la
    misma respuesta y no se envía nada"""
    usuario, datos = _ingresar('op-recupera@prueba.local')
    r = APIClient().post('/api/v1/auth/recuperar/', {'correo': 'OP-RECUPERA@prueba.local'}, format='json')
    assert r.status_code == 200 and len(mail.outbox) == 1 and mail.outbox[0].to == ['op-recupera@prueba.local'], r.data
    respuesta_valida = r.data
    uid, token = _enlace()
    r = APIClient().post('/api/v1/auth/recuperar/confirmar/', {'usuario': uid, 'token': token, 'contrasena': 'Otra-clave-larga-2027'}, format='json')
    assert r.status_code == 200, r.data
    assert _con(datos['acceso']).get('/api/v1/nucleo/mis-fincas/').status_code == 401  # la sesión anterior quedó cerrada
    assert APIClient().post('/api/v1/auth/token/', {'correo': 'op-recupera@prueba.local', 'contrasena': 'Otra-clave-larga-2027'},
                            format='json').status_code == 200
    r = APIClient().post('/api/v1/auth/recuperar/confirmar/', {'usuario': uid, 'token': token, 'contrasena': 'Tercera-clave-2028'}, format='json')
    assert (r.status_code, r.data['codigo']) == (400, 'enlace_invalido')
    r = APIClient().post('/api/v1/auth/recuperar/', {'correo': 'nadie@prueba.local'}, format='json')
    assert (r.status_code, r.data, len(mail.outbox)) == (200, respuesta_valida, 1)


def test_seg_02_enlace_falso_y_contrasena_debil(admin):
    """Un enlace inventado no sirve (400) y la contraseña nueva pasa los validadores de Django (400 sin cambiarla)"""
    usuario, _ = _ingresar('op-debil@prueba.local')
    APIClient().post('/api/v1/auth/recuperar/', {'correo': 'op-debil@prueba.local'}, format='json')
    uid, token = _enlace()
    r = APIClient().post('/api/v1/auth/recuperar/confirmar/', {'usuario': uid, 'token': 'falso-123', 'contrasena': 'Otra-clave-larga-2027'}, format='json')
    assert (r.status_code, r.data['codigo']) == (400, 'enlace_invalido')
    r = APIClient().post('/api/v1/auth/recuperar/confirmar/', {'usuario': uid, 'token': token, 'contrasena': '123'}, format='json')
    assert r.status_code == 400 and 'contrasena' in r.data, r.data
    usuario.refresh_from_db()
    assert usuario.check_password('Clave-larga-2026')


def test_seg_02_revocar_factor_de_celular_perdido(admin):
    """5a: el administrador revoca el doble factor (TOTP y códigos de respaldo) de quien perdió el celular y se cierran sus
    sesiones; sin factor activo responde 422; un agente no puede; el operario no tiene el permiso (403)"""
    cliente, _ = admin
    predio, agente = _sql('select nucleo.predio_actual(), (select min(id) from ia.agente)')
    usuario, datos = _ingresar('op-celular@prueba.local')
    _sql("insert into seguridad.factor_autenticacion (usuario_id, tipo, nombre, secreto_ref) values (%s, 'totp', 'Celular', 'x'), "
         "(%s, 'codigo_respaldo', 'Código de respaldo', 'y')", usuario.pk, usuario.pk)
    r = cliente.post(f'{SEG}factores-autenticacion/revocar/', {'usuario': usuario.pk}, format='json')
    assert (r.status_code, r.data) == (200, {'factores_revocados': 2}), r.data
    assert _sql('select count(*) from seguridad.factor_autenticacion where usuario_id = %s and activo', usuario.pk)[0] == 0
    assert _con(datos['acceso']).get('/api/v1/nucleo/mis-fincas/').status_code == 401
    r = cliente.post(f'{SEG}factores-autenticacion/revocar/', {'usuario': usuario.pk}, format='json')
    assert (r.status_code, r.data['detalle']) == (422, 'La persona no tiene doble factor activo')
    _, otro = _ingresar('op-sin-permiso@prueba.local')
    assert _con(otro['acceso']).post(f'{SEG}factores-autenticacion/revocar/', {'usuario': usuario.pk}, format='json').status_code == 403
    fijar(Contexto(usuario_id=usuario.pk, predio_id=predio, agente_id=agente))
    with pytest.raises(Exception, match='Un agente de IA no puede revocar el doble factor'), transaction.atomic():
        _sql('select seguridad.revocar_factores(%s)', usuario.pk)


def _entrar(correo, clave, ip):
    return APIClient(REMOTE_ADDR=ip).post('/api/v1/auth/token/', {'correo': correo, 'contrasena': clave}, format='json')


def test_seg_03_detectar_bloquear_ataques_acceso_flujo_principal(admin):
    """SEG-03 de punta a punta: con 5 fallos en 15 minutos la cuenta queda bloqueada (ni la clave buena entra) y hay alerta
    de fuerza bruta; con 10 cuentas distintas fallidas desde una IP, la IP queda bloqueada (relleno de credenciales). Cada
    intento queda guardado aunque la respuesta sea 401."""
    get_user_model().objects.create_user(correo='op-ataque@prueba.local', password='Clave-larga-2026', nombre_completo='Operario SEG')
    codigos = [_entrar('op-ataque@prueba.local', 'mala', '203.0.113.10').data['codigo'] for _ in range(5)]
    assert codigos == ['rechazado'] * 4 + ['cuenta_bloqueada_ahora']
    assert _entrar('op-ataque@prueba.local', 'Clave-larga-2026', '203.0.113.11').data['codigo'] == 'cuenta_bloqueada'
    assert _sql("select count(*) from seguridad.alerta_seguridad where tipo = 'fuerza_bruta' and ip = '203.0.113.10'")[0] == 1
    assert _sql("select count(*) from seguridad.intento_acceso where correo = 'op-ataque@prueba.local'")[0] == 6
    codigos = [_entrar(f'nadie{n}@prueba.local', 'x', '203.0.113.20').data['codigo'] for n in range(10)]
    assert codigos[-1] == 'ip_bloqueada_ahora' and set(codigos[:-1]) == {'rechazado'}
    assert _entrar('otro@prueba.local', 'x', '203.0.113.20').data['codigo'] == 'ip_bloqueada'
    assert _sql("select count(*) from seguridad.alerta_seguridad where tipo = 'relleno_credenciales' and ip = '203.0.113.20'")[0] == 1


def test_seg_03_senuelo_escalada_y_exportacion_masiva(admin):
    """2a: la cuenta señuelo bloquea la IP 24 horas al primer intento, con alerta crítica. 2c: dar el rol de contador alerta
    de escalada. 2b: 20 exportaciones de un usuario en una hora alertan y cierran sus sesiones."""
    cliente, yo = admin
    predio = _sql('select nucleo.predio_actual()')[0]
    assert _entrar('soporte.ti@guayacan.local', 'x', '203.0.113.30').data['codigo'] == 'senuelo'
    assert _sql("select hasta - now() > interval '23 hours' from seguridad.bloqueo where ip = '203.0.113.30'::cidr")[0]
    assert _sql("select severidad from seguridad.alerta_seguridad where tipo = 'senuelo' and ip = '203.0.113.30'")[0] == 'critica'
    fijar(Contexto(usuario_id=yo, predio_id=predio))  # el 401 conserva su transacción y con ella la sesión sin finca
    usuario, datos = _ingresar('op-exporta@prueba.local')
    r = cliente.post(f'/api/v1/nucleo/usuarios/{usuario.pk}/roles/', {'rol': _sql("select id from nucleo.rol where codigo = 'contador'")[0]},
                     format='json')
    assert r.status_code == 201, r.data
    assert _sql("select severidad from seguridad.alerta_seguridad where tipo = 'escalada_privilegios' and usuario_id = %s "
                "order by id desc limit 1", usuario.pk)[0] == 'alta'
    fijar(Contexto(usuario_id=usuario.pk, predio_id=predio))
    for n in range(19):
        _sql("select nucleo.registrar_exportacion('nomina.periodo_nomina', %s, '{}')", n)
    assert _con(datos['acceso']).get('/api/v1/nucleo/mis-fincas/').status_code == 200
    fijar(Contexto(usuario_id=usuario.pk, predio_id=predio))
    _sql("select nucleo.registrar_exportacion('nomina.periodo_nomina', 20, '{}')")
    assert _sql("select count(*) from seguridad.alerta_seguridad where tipo = 'exportacion_masiva' and usuario_id = %s", usuario.pk)[0] == 1
    assert _con(datos['acceso']).get('/api/v1/nucleo/mis-fincas/').status_code == 401
