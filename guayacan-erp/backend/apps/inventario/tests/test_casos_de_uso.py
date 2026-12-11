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


@pytest.fixture
def inv_02(inv_01):
    """Operario y vendedor con la API, y el lote de huevo (21 días al ambiente, 35 refrigerado, 5 de margen) por recibir
    en la bodega B01. Devuelve (operario, vendedor, lote)."""
    _, _, vendedor, _ = inv_01
    predio = _fila('select nucleo.predio_actual()')[0]
    producto, bodega = _fila("select (select id from inventario.producto where sku = 'HUE-AA-30'), (select id from inventario.bodega where codigo = 'B01')")
    lote = {'producto': producto, 'bodega': bodega, 'origen': 'produccion', 'fecha_produccion': '2026-11-20',
            'cantidad_inicial': '40', 'costo_unitario': '11918'}
    return _api('operario_granja', 'operario-inv02@prueba.local', predio), vendedor, lote


def test_inv_02_recibir_lote_bodega_etiquetarlo_flujo_principal(inv_02):
    """INV-02 de punta a punta: el operario recibe el lote sin código -> la base arma HUE-AA-30-20261120-n, estima el
    vencimiento (21 días, límite de venta 5 antes), crea la entrada del kardex, la huella y la etiqueta QR pendiente;
    la PWA la imprime y la marca impresa. Un segundo lote del mismo día toma el siguiente número."""
    operario, _, lote = inv_02
    r = operario.post('/api/v1/inventario/lotes-inventario/', lote, format='json')
    assert r.status_code == 201, r.data
    d = r.data
    assert d['codigo_lote'].startswith('HUE-AA-30-20261120-') and d['condicion_almacenamiento'] == 'ambiente'
    assert (d['fecha_vencimiento'], d['fecha_limite_venta']) == ('2026-12-11', '2026-12-06')
    assert float(d['cantidad_disponible']) == 40
    assert d['etiqueta']['codigo'] == d['codigo_lote'] and d['etiqueta']['impresa_en'] is None
    assert _fila("select count(*) from inventario.movimiento_inventario where lote_inventario_id = %s and tipo = 'entrada'", d['id'])[0] == 1
    assert _fila("select count(*) from comercial.huella_trazabilidad where lote_inventario_id = %s and hecho = 'lote_creado'", d['id'])[0] == 1
    r = operario.patch(f"/api/v1/inventario/etiquetas/{d['etiqueta']['id']}/", {'impresa_en': '2026-11-20T08:00:00-05:00'}, format='json')
    assert r.status_code == 200, r.data
    otro = operario.post('/api/v1/inventario/lotes-inventario/', lote, format='json').data['codigo_lote']
    assert int(otro.rsplit('-', 1)[1]) == int(d['codigo_lote'].rsplit('-', 1)[1]) + 1


def test_inv_02_bodega_refrigerada(inv_02):
    """2a: en la nevera el lote queda refrigerado aunque pidan 'ambiente' y usa la vida útil refrigerada (35 días)"""
    operario, _, lote = inv_02
    nevera = _fila("select id from inventario.bodega where codigo = 'NEV-01'")[0]
    r = operario.post('/api/v1/inventario/lotes-inventario/', {**lote, 'bodega': nevera, 'condicion_almacenamiento': 'ambiente'}, format='json')
    assert r.status_code == 201, r.data
    assert (r.data['condicion_almacenamiento'], r.data['fecha_vencimiento']) == ('refrigerado', '2026-12-25')


def test_inv_02_codigo_repetido_y_vencimiento_manual(inv_02):
    """Un código de lote ya usado en la finca (aun de otro producto: su etiqueta lo identifica) da 409; vencimiento
    manual sin fecha lo rechaza la base: 422"""
    operario, _, lote = inv_02
    assert operario.post('/api/v1/inventario/lotes-inventario/', {**lote, 'codigo_lote': 'PRB-L1'}, format='json').status_code == 201
    otro_producto = _fila("select id from inventario.producto where sku = 'COR-PIE'")[0]
    r = operario.post('/api/v1/inventario/lotes-inventario/', {**lote, 'producto': otro_producto, 'codigo_lote': 'PRB-L1'}, format='json')
    assert r.status_code == 409, r.data
    r = operario.post('/api/v1/inventario/lotes-inventario/', {**lote, 'origen_vencimiento': 'manual'}, format='json')
    assert r.status_code == 422, r.data


def test_inv_02_recibe_quien_tiene_el_permiso(inv_02):
    """inventario.recibir_lote (administrador, encargado, operario): el vendedor no recibe lotes ni marca etiquetas"""
    operario, vendedor, lote = inv_02
    assert vendedor.post('/api/v1/inventario/lotes-inventario/', lote, format='json').status_code == 403
    etiqueta = operario.post('/api/v1/inventario/lotes-inventario/', lote, format='json').data['etiqueta']['id']
    assert vendedor.patch(f'/api/v1/inventario/etiquetas/{etiqueta}/', {'impresa_en': '2026-11-20T08:00:00-05:00'},
                          format='json').status_code == 403
    assert vendedor.get('/api/v1/inventario/lotes-inventario/').status_code == 200


@pytest.fixture
def inv_04(inv_01, inv_02):
    """Un lote de 40 huevos recibido en B01 por el operario. Devuelve (operario, encargado, vendedor, lote)."""
    _, encargado, vendedor, _ = inv_01
    operario, _, lote = inv_02
    return operario, encargado, vendedor, operario.post('/api/v1/inventario/lotes-inventario/', lote, format='json').data


@pytest.fixture
def inv_03(inv_01, inv_02):
    """Un lote de huevo producido hoy (fecha relativa: se puede vender). Devuelve (encargado, vendedor, lote)."""
    _, encargado, vendedor, _ = inv_01
    operario, _, lote = inv_02
    hoy = _fila('select current_date')[0].isoformat()
    return encargado, vendedor, operario.post('/api/v1/inventario/lotes-inventario/', {**lote, 'fecha_produccion': hoy}, format='json').data


def test_inv_03_escanear_codigo_pesar_bascula_flujo_principal(inv_03):
    """INV-03 de punta a punta: el vendedor escanea la etiqueta del lote -> la base encuentra la etiqueta, resultado ok y
    la respuesta trae producto, vencimiento y estado; luego pesa en la báscula (el neto lo calcula el servidor) y una
    reserva respaldada por ese pesaje estable pasa."""
    _, vendedor, lote = inv_03
    r = vendedor.post('/api/v1/inventario/lecturas-codigo/', {'codigo_leido': lote['codigo_lote'], 'accion': 'salida',
                      'resultado': 'desconocido'}, format='json')
    assert r.status_code == 201, r.data
    assert (r.data['resultado'], r.data['etiqueta'], r.data['usuario'] is not None) == ('ok', lote['etiqueta']['id'], True)
    assert (r.data['lote']['codigo_lote'], r.data['lote']['estado']) == (lote['codigo_lote'], 'disponible')
    r = vendedor.post('/api/v1/inventario/pesajes/', {'peso_bruto_kg': '2.150', 'tara_kg': '0.150', 'estable': True,
                      'origen': 'bascula_automatica'}, format='json')
    assert (r.status_code, r.data['peso_neto_kg']) == (201, '2.000'), r.data
    _fila("insert into inventario.movimiento_inventario (lote_inventario_id, tipo, cantidad, costo_unitario, documento_tipo, "
          "documento_id, usuario_id, pesaje_id) values (%s, 'reserva', 1, 0, 'prueba', 1, %s, %s) returning id",
          lote['id'], r.data['usuario'], r.data['id'])


def test_inv_03_alternos(inv_03):
    """2a código desconocido; una etiqueta de un lote bloqueado que se quiere sacar: rechazado (consultarla sí es ok).
    3a peso digitado queda marcado. 3b un peso no estable no respalda una venta: la base lo rechaza. Una lectura no se
    edita: 422."""
    encargado, vendedor, lote = inv_03
    r = vendedor.post('/api/v1/inventario/lecturas-codigo/', {'codigo_leido': 'NO-EXISTE', 'accion': 'consulta'}, format='json')
    assert (r.status_code, r.data['resultado'], r.data['lote']) == (201, 'desconocido', None), r.data
    assert encargado.post('/api/v1/inventario/bloqueos-lote/', {'lote_inventario': lote['id'], 'motivo': 'calidad'},
                          format='json').status_code == 201
    leer = lambda accion: vendedor.post('/api/v1/inventario/lecturas-codigo/', {'codigo_leido': lote['codigo_lote'],  # noqa: E731
                                        'accion': accion}, format='json').data
    assert (leer('despacho')['resultado'], leer('consulta')['resultado']) == ('rechazado', 'ok')
    assert vendedor.patch(f"/api/v1/inventario/lecturas-codigo/{leer('consulta')['id']}/", {'accion': 'salida'},
                          format='json').status_code == 422
    r = vendedor.post('/api/v1/inventario/pesajes/', {'peso_bruto_kg': '1', 'estable': False, 'origen': 'digitado'}, format='json')
    assert (r.status_code, r.data['origen'], r.data['peso_neto_kg']) == (201, 'digitado', '1.000'), r.data
    with pytest.raises(Exception, match='peso no estable'):
        _fila("insert into inventario.movimiento_inventario (lote_inventario_id, tipo, cantidad, costo_unitario, documento_tipo, "
              "documento_id, usuario_id, pesaje_id) values (%s, 'salida_venta', 1, 0, 'prueba', 1, %s, %s) returning id",
              lote['id'], r.data['usuario'], r.data['id'])


def _mover(cliente, lote, **datos):
    return cliente.post('/api/v1/inventario/movimientos-inventario/', {'lote_inventario': lote['id'], **datos}, format='json')


def _lote(cliente, lote):
    return cliente.get(f"/api/v1/inventario/lotes-inventario/{lote['id']}/").data


def test_inv_04_registrar_merma_ajuste_traslado_flujo_principal(inv_04):
    """INV-04 de punta a punta: el operario registra una merma (rota) y un consumo; la base baja el saldo y el movimiento
    lleva el costo del lote y quién lo hizo. Luego traslada el lote completo a la nevera: salida y entrada en el kardex,
    mismo saldo, queda refrigerado y el vencimiento se recalcula con la vida útil refrigerada."""
    operario, _, _, lote = inv_04
    r = _mover(operario, lote, tipo='merma', cantidad='5', causa_merma='roto')
    assert r.status_code == 201, r.data
    assert (r.data['costo_unitario'], r.data['documento_tipo'], r.data['usuario'] is not None) == ('11918.00', 'inv_04', True)
    assert _mover(operario, lote, tipo='consumo_interno', cantidad='2').status_code == 201
    assert float(_lote(operario, lote)['cantidad_disponible']) == 33
    nevera = _fila("select id from inventario.bodega where codigo = 'NEV-01'")[0]
    r = operario.post(f"/api/v1/inventario/lotes-inventario/{lote['id']}/trasladar/", {'bodega': nevera}, format='json')
    assert r.status_code == 200, r.data
    assert (r.data['bodega'], r.data['condicion_almacenamiento'], r.data['fecha_vencimiento']) == (nevera, 'refrigerado', '2026-12-25')
    assert float(r.data['cantidad_disponible']) == 33
    assert _fila("select string_agg(tipo || ':' || cantidad::int, ',' order by id) from inventario.movimiento_inventario "
                 "where lote_inventario_id = %s and tipo like 'traslado%%'", lote['id'])[0] == 'traslado_salida:33,traslado_entrada:33'


def test_inv_04_alternos(inv_04):
    """3a merma sin causa y merma 'otro' sin observación: 422. 4a más de lo disponible: 422. Una entrada o venta no
    entra por aquí: 400. Trasladar a la misma bodega: 422."""
    operario, _, _, lote = inv_04
    r = _mover(operario, lote, tipo='merma', cantidad='1')
    assert r.status_code == 422 and 'Toda merma debe indicar su causa' in str(r.data), r.data
    assert _mover(operario, lote, tipo='merma', cantidad='1', causa_merma='otro').status_code == 422
    assert _mover(operario, lote, tipo='merma', cantidad='1', causa_merma='otro', observacion='Se cayó la cubeta').status_code == 201
    r = _mover(operario, lote, tipo='consumo_interno', cantidad='100')
    assert r.status_code == 422 and 'Inventario insuficiente' in str(r.data), r.data
    assert _mover(operario, lote, tipo='entrada', cantidad='1').status_code == 400
    r = operario.post(f"/api/v1/inventario/lotes-inventario/{lote['id']}/trasladar/", {'bodega': lote['bodega']}, format='json')
    assert r.status_code == 422, r.data


def test_inv_04_corregir_con_movimiento_contrario(inv_04):
    """4b: un movimiento no se edita (PATCH: 422); se corrige con el contrario, que es un ajuste del encargado"""
    operario, encargado, _, lote = inv_04
    mov = _mover(operario, lote, tipo='merma', cantidad='3', causa_merma='plaga').data
    assert operario.patch(f"/api/v1/inventario/movimientos-inventario/{mov['id']}/", {'cantidad': '2'}, format='json').status_code == 422
    assert _mover(encargado, lote, tipo='ajuste_entrada', cantidad='1').status_code == 201
    assert float(_lote(operario, lote)['cantidad_disponible']) == 38


def test_inv_04_permisos(inv_04):
    """El operario registra mermas pero no ajustes (inventario.ajustar_inventario); el vendedor ni mueve ni traslada"""
    operario, _, vendedor, lote = inv_04
    assert _mover(operario, lote, tipo='ajuste_salida', cantidad='1').status_code == 403
    assert _mover(vendedor, lote, tipo='merma', cantidad='1', causa_merma='roto').status_code == 403
    assert vendedor.post(f"/api/v1/inventario/lotes-inventario/{lote['id']}/trasladar/", {'bodega': lote['bodega']},
                         format='json').status_code == 403


@pytest.fixture
def inv_05(inv_01, inv_02):
    """Bodega nueva PRB-CNT con dos lotes de 40 huevos y un lote de 40 en B01 (para el hallazgo).
    Devuelve (operario, encargado, vendedor, bodega, [lote1, lote2], lote_b01)."""
    _, encargado, vendedor, _ = inv_01
    operario, _, lote = inv_02
    bodega = encargado.post('/api/v1/inventario/bodegas/', {'codigo': 'PRB-CNT', 'nombre': 'Bodega de conteo'}, format='json').data['id']
    lotes = [operario.post('/api/v1/inventario/lotes-inventario/', {**lote, 'bodega': bodega}, format='json').data for _ in range(2)]
    return operario, encargado, vendedor, bodega, lotes, operario.post('/api/v1/inventario/lotes-inventario/', lote, format='json').data


def _contar(cliente, conteo, lote, cantidad):
    return cliente.post(f'/api/v1/inventario/conteos/{conteo}/detalles/', {'lote_inventario': lote['id'], 'cantidad_contada': cantidad},
                        format='json')


def test_inv_05_hacer_conteo_fisico_flujo_principal(inv_05):
    """INV-05 de punta a punta: el encargado abre el conteo -> la base congela 40 por lote; el operario cuenta 38 y 40 y
    encuentra un lote de B01 (2a hallazgo); al cerrar salen las diferencias; el encargado aprueba: un ajuste de salida de
    2 en el kardex, el hallazgo no se ajusta y se publica inventario.conteo_ajustado."""
    operario, encargado, _, bodega, (l1, l2), ajeno = inv_05
    r = encargado.post('/api/v1/inventario/conteos/', {'bodega': bodega}, format='json')
    assert (r.status_code, r.data['estado'], r.data['diferencias']) == (201, 'en_curso', None), r.data
    conteo = r.data['id']
    detalles = operario.get(f'/api/v1/inventario/conteos/{conteo}/detalles/').data['results']
    assert sorted((d['lote_inventario'], d['cantidad_sistema'], d['cantidad_contada']) for d in detalles) == \
        [(l1['id'], '40.00', None), (l2['id'], '40.00', None)]
    assert _contar(operario, conteo, l1, '39').status_code == 201
    r = _contar(operario, conteo, l1, '38')  # contar otra vez corrige lo contado
    assert (r.status_code, r.data['cantidad_contada']) == (201, '38.00'), r.data
    assert _contar(operario, conteo, l2, '40').status_code == 201
    r = _contar(operario, conteo, ajeno, '5')
    assert (r.data['hallazgo'], r.data['cantidad_sistema']) == (True, '0.00'), r.data
    r = operario.post(f'/api/v1/inventario/conteos/{conteo}/cerrar/')
    assert r.status_code == 200, r.data
    assert [(d['lote_inventario'], float(d['diferencia']), d['hallazgo']) for d in r.data['diferencias']] == \
        [(l1['id'], -2, False), (ajeno['id'], 5, True)]
    r = encargado.post(f'/api/v1/inventario/conteos/{conteo}/ajustar/')
    assert (r.status_code, r.data['estado']) == (200, 'ajustado'), r.data
    assert r.data['diferencias'][0]['movimiento_ajuste'] is not None and r.data['diferencias'][1]['movimiento_ajuste'] is None
    assert float(_lote(operario, l1)['cantidad_disponible']) == 38 and float(_lote(operario, ajeno)['cantidad_disponible']) == 40
    assert _fila("select count(*) from nucleo.evento_salida where tipo_evento = 'inventario.conteo_ajustado' and entidad_id = %s", conteo)[0] == 1


def test_inv_05_alternos(inv_05):
    """Cerrar con lotes sin contar: 422; un segundo conteo abierto en la bodega: 409; contar o cambiar lo contado de un
    conteo cerrado (no está en curso): 422; ajustar uno en curso: 422; contar negativo: 422."""
    operario, encargado, _, bodega, (l1, l2), _ = inv_05
    conteo = encargado.post('/api/v1/inventario/conteos/', {'bodega': bodega}, format='json').data['id']
    assert encargado.post('/api/v1/inventario/conteos/', {'bodega': bodega}, format='json').status_code == 409
    assert _contar(operario, conteo, l1, '-1').status_code == 422
    detalle = _contar(operario, conteo, l1, '40').data['id']
    r = operario.post(f'/api/v1/inventario/conteos/{conteo}/cerrar/')
    assert r.status_code == 422 and 'Faltan 1 lotes por contar' in str(r.data), r.data
    assert encargado.post(f'/api/v1/inventario/conteos/{conteo}/ajustar/').status_code == 422
    assert _contar(operario, conteo, l2, '40').status_code == 201
    assert operario.post(f'/api/v1/inventario/conteos/{conteo}/cerrar/').status_code == 200
    assert _contar(operario, conteo, l2, '41').status_code == 422
    assert operario.patch(f'/api/v1/inventario/conteos/{conteo}/detalles/{detalle}/', {'cantidad_contada': '1'},
                          format='json').status_code == 422


def test_inv_05_permisos(inv_05):
    """Abrir y contar exige inventario.registrar_movimiento (el vendedor no: 403); aprobar los ajustes exige
    inventario.ajustar_inventario (el operario no: 403)."""
    operario, encargado, vendedor, bodega, (l1, l2), _ = inv_05
    assert vendedor.post('/api/v1/inventario/conteos/', {'bodega': bodega}, format='json').status_code == 403
    conteo = operario.post('/api/v1/inventario/conteos/', {'bodega': bodega}, format='json').data['id']
    assert _contar(vendedor, conteo, l1, '40').status_code == 403
    assert _contar(operario, conteo, l1, '40').status_code == 201 and _contar(operario, conteo, l2, '40').status_code == 201
    assert operario.post(f'/api/v1/inventario/conteos/{conteo}/cerrar/').status_code == 200
    assert operario.post(f'/api/v1/inventario/conteos/{conteo}/ajustar/').status_code == 403
    assert encargado.post(f'/api/v1/inventario/conteos/{conteo}/ajustar/').status_code == 200


def test_inv_06_vigilar_vencimientos_liquidar_flujo_principal(inv_02):
    """INV-06 de punta a punta (huevo: 21 días de vida, 5 de margen, alerta a 4 días; precio público $19.500 y 15 % de
    descuento): producido hoy es verde; hace 14 días es amarillo con precio de liquidación $16.575; hace 18 días ya pasó
    su límite de venta: rojo, sin precio y el catálogo no lo ofrece. La tarea de la noche marca vencido el de hace 25
    días y sale de las alertas."""
    operario, vendedor, lote = inv_02
    hace = lambda dias: _fila('select current_date - %s', dias)[0].isoformat()  # noqa: E731
    ids = {dias: operario.post('/api/v1/inventario/lotes-inventario/', {**lote, 'fecha_produccion': hace(dias)}, format='json').data['id']
           for dias in (0, 14, 18, 25)}
    r = vendedor.get('/api/v1/inventario/alertas-vencimiento/')
    assert r.status_code == 200, r.data
    alertas = {a['lote_inventario_id']: a for a in r.data if a['lote_inventario_id'] in ids.values()}
    assert (alertas[ids[0]]['semaforo'], alertas[ids[0]]['precio_liquidacion']) == ('verde', None)
    assert (alertas[ids[14]]['semaforo'], alertas[ids[14]]['precio_liquidacion']) == ('amarillo', 16575)
    assert (alertas[ids[18]]['semaforo'], alertas[ids[18]]['precio_liquidacion']) == ('rojo', None)
    assert _fila('select inventario.puede_venderse(l) from inventario.lote_inventario l where id = %s', ids[18])[0] is False
    assert _fila('select inventario.marcar_vencidos()')[0] >= 1
    assert _lote(vendedor, {'id': ids[25]})['estado'] == 'vencido'
    rojos = vendedor.get('/api/v1/inventario/alertas-vencimiento/', {'semaforo': 'rojo'}).data
    assert ids[18] in [a['lote_inventario_id'] for a in rojos] and ids[25] not in [a['lote_inventario_id'] for a in rojos]
    assert vendedor.get('/api/v1/inventario/alertas-vencimiento/', {'semaforo': 'azul'}).status_code == 400


@pytest.fixture
def inv_07(inv_01, inv_02):
    """Un lote de 40 huevos recibido en la nevera NEV-01 (tolerancia 30 minutos). Devuelve (encargado, operario, vendedor, lote)."""
    _, encargado, vendedor, _ = inv_01
    operario, _, lote = inv_02
    nevera = _fila("select id from inventario.bodega where codigo = 'NEV-01'")[0]
    hoy = _fila('select current_date')[0].isoformat()  # al liberar, un lote pasado de su vencimiento queda vencido
    return encargado, operario, vendedor, operario.post('/api/v1/inventario/lotes-inventario/', {**lote, 'bodega': nevera,
                                                        'fecha_produccion': hoy}, format='json').data


def _decidir(cliente, bloqueo, **datos):
    return cliente.post(f'/api/v1/inventario/bloqueos-lote/{bloqueo}/decidir/', datos, format='json')


def _bloqueo(lote, motivo):
    return _fila('select id from inventario.bloqueo_lote where lote_inventario_id = %s and motivo = %s', lote['id'], motivo)[0]


def test_inv_07_vigilar_cadena_frio_decidir_sobre_flujo_principal(inv_07):
    """INV-07 de punta a punta: la nevera sale de rango; a los 10 minutos nada (2a), a los 45 la base bloquea el lote;
    el encargado lo revisa y lo libera con observación; queda quién decidió y el lote vuelve a estar disponible. 3b: la
    decisión no cambia."""
    encargado, _, _, lote = inv_07
    _fila("insert into iot.dispositivo (codigo, tipo, topico_mqtt) values ('PRB-REG', 'registrador_temperatura', 'prueba/frio') returning id")
    sensor = _fila("insert into iot.sensor (dispositivo_id, codigo, magnitud, unidad) select id, 'PRB-T', 'temperatura', '°C' "
                   "from iot.dispositivo where codigo = 'PRB-REG' returning id")[0]
    excursion = _fila('insert into inventario.excursion_temperatura (sensor_id, bodega_id, inicio, temperatura_extrema_c, minutos_fuera) '
                      "values (%s, %s, now() - interval '10 minutes', 11.5, 10) returning id", sensor, lote['bodega'])[0]
    assert _lote(encargado, lote)['estado'] == 'disponible'
    _fila("update inventario.excursion_temperatura set minutos_fuera = 45, fin = now(), estado = 'cerrada' where id = %s returning id", excursion)
    assert _lote(encargado, lote)['estado'] == 'bloqueado'
    bloqueo = _bloqueo(lote, 'cadena_frio')
    r = _decidir(encargado, bloqueo, decision='liberado', observacion='Revisado: huevo íntegro, temperatura recuperada')
    assert r.status_code == 200, r.data
    assert r.data['decision'] == 'liberado' and r.data['decidido_por'] is not None and r.data['decidido_en']
    assert _lote(encargado, lote)['estado'] == 'disponible'
    r = _decidir(encargado, bloqueo, decision='descartado', observacion='Cambio de opinión')
    assert r.status_code == 422 and 'ya fue decidido' in str(r.data), r.data
    r = encargado.patch(f'/api/v1/inventario/bloqueos-lote/{bloqueo}/', {'decision': 'descartado', 'observacion': 'x'}, format='json')
    assert r.status_code == 422, r.data


def test_inv_07_bloqueo_a_mano_y_descarte(inv_07):
    """El encargado bloquea a mano por calidad; descartar crea la merma de lo disponible (paso 4). Sin observación o con
    una decisión que no existe: 400."""
    encargado, _, _, lote = inv_07
    r = encargado.post('/api/v1/inventario/bloqueos-lote/', {'lote_inventario': lote['id'], 'motivo': 'calidad'}, format='json')
    assert r.status_code == 201, r.data
    assert _lote(encargado, lote)['estado'] == 'bloqueado'
    assert _decidir(encargado, r.data['id'], decision='descartado').status_code == 400
    assert _decidir(encargado, r.data['id'], decision='pendiente', observacion='x').status_code == 400
    assert _decidir(encargado, r.data['id'], decision='descartado', observacion='Cáscara contaminada').status_code == 200
    assert float(_lote(encargado, lote)['cantidad_disponible']) == 0
    assert _fila("select cantidad::int from inventario.movimiento_inventario where lote_inventario_id = %s and tipo = 'merma' "
                 "and causa_merma = 'calidad' and documento_tipo = 'bloqueo_lote'", lote['id'])[0] == 40


def test_inv_07_retiro_abierto(inv_07):
    """Con el retiro del mercado abierto (VTA-12) el lote no se libera (422), pero sí se descarta"""
    encargado, _, _, lote = inv_07
    _fila("select comercial.abrir_retiro(%s, 'Prueba de retiro')", lote['id'])
    bloqueo = _bloqueo(lote, 'retiro')
    r = _decidir(encargado, bloqueo, decision='liberado', observacion='Parece bien')
    assert r.status_code == 422 and 'retiro abierto' in str(r.data), r.data
    assert _decidir(encargado, bloqueo, decision='descartado', observacion='Se destruye por el retiro').status_code == 200


def test_inv_07_decide_quien_tiene_el_permiso(inv_07):
    """inventario.decidir_bloqueo (administrador, encargado): el operario no bloquea ni decide; todos consultan"""
    encargado, operario, vendedor, lote = inv_07
    assert operario.post('/api/v1/inventario/bloqueos-lote/', {'lote_inventario': lote['id'], 'motivo': 'calidad'},
                         format='json').status_code == 403
    bloqueo = encargado.post('/api/v1/inventario/bloqueos-lote/', {'lote_inventario': lote['id'], 'motivo': 'sanitario'}, format='json').data['id']
    assert _decidir(operario, bloqueo, decision='liberado', observacion='x').status_code == 403
    assert vendedor.get('/api/v1/inventario/bloqueos-lote/').status_code == 200
