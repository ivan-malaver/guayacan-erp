"""La app seguridad solo la usa quien atiende alertas; el secreto del segundo factor nunca sale por la API."""
import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from rest_framework.test import APIClient

from guayacan.autenticacion import emitir_tokens

RUTAS = ['factores-autenticacion', 'sesiones-usuario', 'intentos-acceso', 'reglas-deteccion', 'bloqueos', 'senuelos',
         'alertas-seguridad', 'incidentes', 'ejecuciones-prueba', 'copias-seguridad']


def _cliente(rol, predio, correo):
    with connection.cursor() as cur:
        cur.execute("insert into nucleo.usuario (nombre_completo, correo, contrasena_hash) values ('Prueba SEG', %s, 'x') returning id", [correo])
        usuario = cur.fetchone()[0]
        cur.execute('insert into nucleo.usuario_rol (usuario_id, rol_id) select %s, id from nucleo.rol where codigo = %s', [usuario, rol])
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {emitir_tokens(get_user_model().objects.get(pk=usuario), predio)['acceso']}")
    return c


@pytest.fixture
def clientes(en_finca):
    with connection.cursor() as cur:
        cur.execute('select u.id, f.predio_id from nucleo.usuario u cross join lateral nucleo.predios_del_usuario(u.id) f order by 2, 1 limit 1')
        usuario_id, predio_id = cur.fetchone()
    en_finca(predio=predio_id, usuario=usuario_id)
    return _cliente('administrador', predio_id, 'admin-seg@prueba.local'), _cliente('operario_granja', predio_id, 'op-seg@prueba.local')


@pytest.mark.parametrize('ruta', RUTAS)
def test_seguridad_solo_para_quien_atiende_alertas(clientes, ruta):
    admin, operario = clientes
    assert operario.get(f'/api/v1/seguridad/{ruta}/').status_code == 403
    assert operario.post(f'/api/v1/seguridad/{ruta}/', {}, format='json').status_code == 403
    assert admin.get(f'/api/v1/seguridad/{ruta}/').status_code == 200


@pytest.mark.parametrize('ruta', ['factores-autenticacion', 'sesiones-usuario', 'intentos-acceso', 'copias-seguridad'])
def test_lo_que_llena_el_sistema_es_de_solo_lectura(clientes, ruta):
    admin, _ = clientes
    assert admin.post(f'/api/v1/seguridad/{ruta}/', {}, format='json').status_code == 405


def test_el_secreto_del_segundo_factor_no_sale(clientes):
    admin, _ = clientes
    with connection.cursor() as cur:
        cur.execute("insert into seguridad.factor_autenticacion (usuario_id, tipo, nombre, secreto_ref) "
                    "select min(id), 'totp', 'Celular', 'vault:secreto-prueba' from nucleo.usuario")
    datos = admin.get('/api/v1/seguridad/factores-autenticacion/').data['results']
    assert datos and all('secreto_ref' not in f for f in datos)
