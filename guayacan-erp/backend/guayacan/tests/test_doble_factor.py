"""SEG-01 y SEG-02 · Doble factor TOTP de punta a punta: inscribir, entrar con el código o con uno de respaldo."""
import pyotp
import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from rest_framework.test import APIClient

from guayacan import doble_factor

CLAVE = 'Clave-larga-2026'


def _fila(sql, *params):
    with connection.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchone()


@pytest.fixture
def contadora(en_finca):
    """Una contadora (su rol exige doble factor) con contraseña, en la primera finca."""
    usuario_id, predio_id = _fila('select u.id, f.predio_id from nucleo.usuario u cross join lateral nucleo.predios_del_usuario(u.id) f '
                                  'order by 2, 1 limit 1')
    en_finca(predio=predio_id, usuario=usuario_id)
    usuario = get_user_model().objects.create_user(correo='contadora-2fa@prueba.local', password=CLAVE, nombre_completo='Contadora')
    _fila("insert into nucleo.usuario_rol (usuario_id, rol_id) select %s, id from nucleo.rol where codigo = 'contador' returning id", usuario.pk)
    return usuario


def _ingresar():
    r = APIClient().post('/api/v1/auth/token/', {'correo': 'contadora-2fa@prueba.local', 'contrasena': CLAVE}, format='json')
    assert r.status_code == 200 and r.data['codigo'] == 'doble_factor_requerido' and 'acceso' not in r.data, r.data
    return r.data


def test_inscribir_y_entrar_con_doble_factor(contadora):
    """La contraseña sola no da tokens: da un desafío. La contadora inscribe su app (un código errado cuenta como intento
    fallido), recibe 10 códigos de respaldo y entra con sesión doble_factor. El secreto queda cifrado. Después entra con un
    código de respaldo, que no sirve dos veces, y con el código de la app."""
    primero = _ingresar()
    assert primero['inscrito'] is False
    cliente = APIClient()
    r = cliente.post('/api/v1/auth/doble-factor/inscribir/', {'desafio': primero['desafio']}, format='json')
    assert r.status_code == 200 and r.data['uri'].startswith('otpauth://totp/GuayacanERP:'), r.data
    secreto, inscripcion = r.data['secreto'], r.data['inscripcion']
    r = cliente.post('/api/v1/auth/doble-factor/inscribir/', {'desafio': primero['desafio'], 'inscripcion': inscripcion, 'codigo': '000000'},
                     format='json')
    assert r.status_code == 401 and r.data['codigo'] == 'codigo_invalido', r.data
    assert _fila("select count(*) from seguridad.intento_acceso where correo = 'contadora-2fa@prueba.local' and motivo_fallo = 'segundo_factor'")[0] == 1
    r = cliente.post('/api/v1/auth/doble-factor/inscribir/', {'desafio': primero['desafio'], 'inscripcion': inscripcion,
                                                              'codigo': pyotp.TOTP(secreto).now()}, format='json')
    assert r.status_code == 200 and r.data['acceso'] and len(r.data['codigos_respaldo']) == 10, r.data
    respaldo = r.data['codigos_respaldo']
    guardado = _fila("select secreto_ref from seguridad.factor_autenticacion where usuario_id = %s and tipo = 'totp'", contadora.pk)[0]
    assert secreto not in guardado and doble_factor.descifrar(guardado) == secreto
    assert _fila("select metodo from seguridad.sesion_usuario where usuario_id = %s", contadora.pk) == ('doble_factor',)

    segundo = _ingresar()
    assert segundo['inscrito'] is True
    r = cliente.post('/api/v1/auth/doble-factor/verificar/', {'desafio': segundo['desafio'], 'codigo': respaldo[0]}, format='json')
    assert r.status_code == 200 and r.data['acceso'], r.data
    r = cliente.post('/api/v1/auth/doble-factor/verificar/', {'desafio': segundo['desafio'], 'codigo': respaldo[0]}, format='json')
    assert r.status_code == 401, r.data
    r = cliente.post('/api/v1/auth/doble-factor/verificar/', {'desafio': segundo['desafio'], 'codigo': pyotp.TOTP(secreto).now()},
                     format='json')
    assert r.status_code == 200 and r.data['acceso'], r.data
    r = cliente.post('/api/v1/auth/doble-factor/inscribir/', {'desafio': segundo['desafio']}, format='json')
    assert r.status_code == 409, r.data


def test_desafio_falso_o_ajeno(contadora):
    """Un desafío inventado no sirve; la inscripción de otra persona tampoco."""
    r = APIClient().post('/api/v1/auth/doble-factor/verificar/', {'desafio': 'falso', 'codigo': '123456'}, format='json')
    assert r.status_code == 401 and r.data['codigo'] == 'desafio_invalido'
    ajena = doble_factor.nueva_inscripcion(contadora.pk + 999999, 'otra@prueba.local')
    assert doble_factor.confirmar_inscripcion(contadora.pk, ajena['inscripcion'], pyotp.TOTP(ajena['secreto']).now(), 'Celular') is None
