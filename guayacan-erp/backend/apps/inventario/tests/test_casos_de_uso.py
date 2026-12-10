"""Pruebas de aceptación de los casos de uso de inventario.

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


def _fila(sql, *params):
    with connection.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchone()


def _api(rol, correo, predio):
    """Cliente de API de una persona nueva con ese rol en la finca."""
    usuario = _fila("insert into nucleo.usuario (nombre_completo, correo, contrasena_hash) values ('Prueba INV', %s, 'x') "
                    "returning id", correo)[0]
    _fila("insert into nucleo.usuario_rol (usuario_id, rol_id) select %s, id from nucleo.rol where codigo = %s returning id", usuario, rol)
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {emitir_tokens(get_user_model().objects.get(pk=usuario), predio)['acceso']}")
    return c


@pytest.fixture
def inv_01(en_finca):
    """Administrador, encargado de finca y vendedor con la API, y el producto nuevo PRB-QUESO (perecedero) por enviar.
    Devuelve (admin, encargado, vendedor, producto)."""
    usuario_id, predio_id = _fila('select u.id, f.predio_id from nucleo.usuario u cross join lateral nucleo.predios_del_usuario(u.id) f '
                                  'order by 2, 1 limit 1')
    en_finca(predio=predio_id, usuario=usuario_id)
    categoria, unidad = _fila('select (select min(id) from inventario.categoria_producto), (select min(id) from inventario.unidad_medida)')
    producto = {'sku': 'PRB-QUESO', 'nombre': 'Queso campesino de prueba', 'categoria': categoria, 'unidad': unidad,
                'tipo': 'producto_terminado', 'se_vende': True, 'perecedero': True, 'vida_util_ambiente_dias': 5,
                'vida_util_refrigerado_dias': 15, 'dias_alerta_venta': 2}
    return (_api('administrador', 'admin-inv01@prueba.local', predio_id), _api('encargado_finca', 'encargado-inv01@prueba.local', predio_id),
            _api('vendedor', 'vendedor-inv01@prueba.local', predio_id), producto)


def test_inv_01_gestionar_productos_unidades_bodegas_flujo_principal(inv_01):
    """INV-01 · El encargado crea un perecedero con su vida útil y una nevera con rango de temperatura y sin sensor (3a);
    el administrador crea una unidad del catálogo compartido; todos consultan."""
    admin, encargado, vendedor, producto = inv_01
    r = encargado.post('/api/v1/inventario/productos/', producto, format='json')
    assert r.status_code == 201, r.data
    assert r.data["vida_util_refrigerado_dias"] == 15
    r = encargado.post('/api/v1/inventario/bodegas/', {'codigo': 'PRB-NEV', 'nombre': 'Nevera de prueba', 'refrigerada': True,
                       'temperatura_min_c': '2', 'temperatura_max_c': '8'}, format='json')
    assert (r.status_code, r.data['sensor_temperatura']) == (201, None), r.data
    r = admin.post('/api/v1/inventario/unidades-medida/', {'codigo': 'PRB-BUL', 'nombre': 'Bulto de prueba', 'factor_base': '50'},
                   format='json')
    assert r.status_code == 201, r.data
    assert vendedor.get('/api/v1/inventario/productos/', {'sku': 'PRB-QUESO'}).status_code == 200


def test_inv_01_alternos_y_permisos(inv_01):
    """1a SKU repetido: 409. Un perecedero sin vida útil o una bodega con el rango al revés: 400. El vendedor no escribe el
    catálogo de la finca y el encargado no escribe el compartido: 403."""
    admin, encargado, vendedor, producto = inv_01
    assert encargado.post('/api/v1/inventario/productos/', producto, format='json').status_code == 201
    assert encargado.post('/api/v1/inventario/productos/', producto, format='json').status_code == 409
    r = encargado.post('/api/v1/inventario/productos/', {**producto, 'sku': 'PRB-QUESO-2', 'vida_util_ambiente_dias': None},
                       format='json')
    assert r.status_code == 400 and 'vida_util_ambiente_dias' in r.data, r.data
    r = encargado.post('/api/v1/inventario/bodegas/', {'codigo': 'PRB-NEV', 'nombre': 'Nevera', 'refrigerada': True,
                       'temperatura_min_c': '8', 'temperatura_max_c': '2'}, format='json')
    assert r.status_code == 400 and 'temperatura_max_c' in r.data, r.data
    assert vendedor.post('/api/v1/inventario/productos/', {**producto, 'sku': 'PRB-X'}, format='json').status_code == 403
    assert encargado.post('/api/v1/inventario/categorias-producto/', {'nombre': 'Prueba'}, format='json').status_code == 403
    assert admin.post('/api/v1/inventario/categorias-producto/', {'nombre': 'Prueba'}, format='json').status_code == 201


@pytest.mark.skip(reason='INV-02: por construir')
def test_inv_02_recibir_lote_bodega_etiquetarlo_flujo_principal():
    """INV-02 · Recibir un lote en bodega y etiquetarlo"""


@pytest.mark.skip(reason='INV-03: por construir')
def test_inv_03_escanear_codigo_pesar_bascula_flujo_principal():
    """INV-03 · Escanear un código y pesar con báscula"""


@pytest.mark.skip(reason='INV-04: por construir')
def test_inv_04_registrar_merma_ajuste_traslado_flujo_principal():
    """INV-04 · Registrar merma, ajuste o traslado"""


@pytest.mark.skip(reason='INV-05: por construir')
def test_inv_05_hacer_conteo_fisico_flujo_principal():
    """INV-05 · Hacer un conteo físico"""


@pytest.mark.skip(reason='INV-06: por construir')
def test_inv_06_vigilar_vencimientos_liquidar_flujo_principal():
    """INV-06 · Vigilar vencimientos y liquidar"""


@pytest.mark.skip(reason='INV-07: por construir')
def test_inv_07_vigilar_cadena_frio_decidir_sobre_flujo_principal():
    """INV-07 · Vigilar la cadena de frío y decidir sobre un lote bloqueado"""
