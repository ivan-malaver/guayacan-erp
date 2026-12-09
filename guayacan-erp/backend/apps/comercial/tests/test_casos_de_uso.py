"""Pruebas de aceptación de los casos de uso de comercial.

Cada función es la prueba del flujo principal de un caso de uso. Están marcadas con @pytest.mark.skip
(«saltar») porque el caso aún no está construido. Al construirlo:
1. Quite la línea @pytest.mark.skip.
2. Escriba la prueba del flujo principal y agregue una por cada flujo alterno de la especificación.
3. Corra pytest desde la carpeta backend (necesita la base cargada; ver INSTALAR.md)."""
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.db import connection, transaction
from rest_framework.test import APIClient

from apps.comercial import services
from guayacan.autenticacion import emitir_tokens
from guayacan.contexto import Contexto, fijar
from guayacan.facturador import FacturadorSimulado
from guayacan.pasarela import PasarelaSimulada


@pytest.fixture
def vta_01(en_finca):
    """Un administrador con la API y el precio vigente de HUE-AA-30 en la lista PUBLICO.
    Devuelve (api, predio_id, producto, lista, precio_id, precio)."""
    usuario_id, predio_id = _fila('select u.id, f.predio_id from nucleo.usuario u cross join lateral nucleo.predios_del_usuario(u.id) f '
                                  'order by 2, 1 limit 1')
    en_finca(predio=predio_id, usuario=usuario_id)
    producto, lista, precio_id, precio = _fila(
        "select p.id, l.id, pp.id, pp.precio_unitario from inventario.producto p join comercial.precio_producto pp "
        "on pp.producto_id = p.id and pp.vigente_hasta is null join comercial.lista_precios l "
        "on l.id = pp.lista_precios_id and l.codigo = 'PUBLICO' where p.sku = 'HUE-AA-30'")
    return _api('administrador', 'admin-vta01@prueba.local', predio_id), predio_id, producto, lista, precio_id, precio


def _precio(api, producto, lista, valor, **extra):
    return api.post('/api/v1/comercial/precios-producto/', {'producto': producto, 'lista_precios': lista, 'precio_unitario': str(valor),
                                                            **extra}, format='json')


def test_vta_01_gestionar_listas_precios_vigencia_flujo_principal(vta_01):
    """VTA-01 · Lista nueva por el CRUD; el precio nuevo cierra el vigente en la misma transacción, publica
    precio.aplicado y es el que toma la línea de un pedido (VTA-03)."""
    admin, _, producto, lista, precio_id, precio = vta_01
    r = admin.post('/api/v1/comercial/listas-precios/', {'codigo': 'PRB-HORECA', 'nombre': 'Hoteles y restaurantes', 'activa': True}, format='json')
    assert r.status_code == 201, r.data
    nuevo = (precio * Decimal('1.05')).quantize(Decimal('0.01'))
    r = _precio(admin, producto, lista, nuevo)
    assert (r.status_code, Decimal(r.data['precio_unitario']), r.data['vigente_hasta'], r.data['aprobado_por'] is not None) == \
        (201, nuevo, None, True), r.data
    assert _fila('select vigente_hasta = %s::timestamptz from comercial.precio_producto where id = %s', r.data['vigente_desde'], precio_id)[0]
    assert _fila("select count(*) from nucleo.evento_salida where tipo_evento = 'precio.aplicado' and entidad_id = %s", r.data['id'])[0] == 1
    tercero = _fila("insert into terceros.tercero (tipo_persona, nombres, es_cliente) values ('natural', 'Cliente VTA-01', true) returning id")[0]
    cliente = _fila("insert into terceros.cliente (tercero_id, segmento) values (%s, 'tienda') returning id", tercero)[0]
    pedido = admin.post('/api/v1/comercial/pedidos/', {'cliente': cliente, 'canal': 'whatsapp'}, format='json')
    assert pedido.status_code == 201, pedido.data
    linea = _linea(admin, pedido.data, producto, 2)
    assert (linea.status_code, Decimal(linea.data['precio_unitario'])) == (201, nuevo), linea.data


def test_vta_01_cambio_mayor_que_el_tope(vta_01):
    """2b: un cambio mayor que variacion_maxima_precio (15 %) pide confirmar; sin confirmar no cambia nada."""
    admin, _, producto, lista, precio_id, precio = vta_01
    nuevo = (precio * Decimal('1.30')).quantize(Decimal('0.01'))
    r = _precio(admin, producto, lista, nuevo)
    assert r.status_code == 400 and 'el máximo es 15' in str(r.data.get('confirmar')), r.data
    assert _fila('select vigente_hasta is null from comercial.precio_producto where id = %s', precio_id)[0]
    assert _precio(admin, producto, lista, nuevo, confirmar=True).status_code == 201


def test_vta_01_margen_bajo_el_minimo(vta_01):
    """2a: con un costo estándar igual al precio el margen queda bajo margen_minimo_venta (25 %): pide confirmar."""
    admin, _, producto, lista, _, precio = vta_01
    _fila("insert into finanzas.costo_estandar (producto_id, vigente_desde, material_directo, mano_obra_directa, cif, "
          "costo_variable_unitario) values (%s, current_date, %s, 0, 0, %s) returning id", producto, precio, precio)
    r = _precio(admin, producto, lista, precio)
    assert r.status_code == 400 and 'el mínimo es 25' in str(r.data['confirmar']), r.data
    assert _precio(admin, producto, lista, precio, confirmar=True).status_code == 201


def test_vta_01_precio_no_se_edita(vta_01):
    """Un precio nunca se edita: PATCH responde 400 y la vigencia no se puede enviar."""
    admin, _, _, _, precio_id, precio = vta_01
    r = admin.patch(f'/api/v1/comercial/precios-producto/{precio_id}/', {'precio_unitario': '1.00'}, format='json')
    assert r.status_code == 400 and 'nunca se edita' in str(r.data['precio_unitario']), r.data
    assert _fila('select precio_unitario from comercial.precio_producto where id = %s', precio_id)[0] == precio


def test_vta_01_cambia_precios_quien_tiene_el_permiso(vta_01):
    """Todos consultan; el vendedor no crea listas ni precios (403)."""
    _, predio, producto, lista, _, precio = vta_01
    vendedor = _api('vendedor', 'vendedor-vta01@prueba.local', predio)
    assert vendedor.get('/api/v1/comercial/precios-producto/').status_code == 200
    assert _precio(vendedor, producto, lista, precio).status_code == 403
    assert vendedor.post('/api/v1/comercial/listas-precios/', {'codigo': 'X', 'nombre': 'X'}, format='json').status_code == 403


@pytest.fixture
def vta_02(en_finca):
    """Una propuesta pendiente del Analista de mercados para HUE-AA-30 en la lista PUBLICO (+10 %), con su solicitud
    en la bandeja, y un administrador con la API. Devuelve (api, propuesta_id, solicitud_id, precio_id, precio)."""
    usuario_id, predio_id = _fila('select u.id, f.predio_id from nucleo.usuario u cross join lateral nucleo.predios_del_usuario(u.id) f '
                                  'order by 2, 1 limit 1')
    en_finca(predio=predio_id, usuario=usuario_id)
    producto, lista, precio_id, precio = _fila(
        "select p.id, l.id, pp.id, pp.precio_unitario from inventario.producto p join comercial.precio_producto pp "
        "on pp.producto_id = p.id and pp.vigente_hasta is null join comercial.lista_precios l "
        "on l.id = pp.lista_precios_id and l.codigo = 'PUBLICO' where p.sku = 'HUE-AA-30'")
    agente = _fila("select id from ia.agente where codigo = 'analista_mercados'")[0]
    nuevo = (precio * Decimal('1.10')).quantize(Decimal('0.01'))
    propuesta = _fila("insert into comercial.propuesta_precio (producto_id, lista_precios_id, precio_actual, precio_propuesto, "
                      "variacion_pct, justificacion, evidencia, agente_id, vence_en) values (%s, %s, %s, %s, 10, "
                      "'Subió el maíz', '[{\"fuente\": \"SIPSA\"}]', %s, now() + interval '72 hours') returning id",
                      producto, lista, precio, nuevo, agente)[0]
    solicitud = _fila("insert into ia.solicitud_aprobacion (agente_id, herramienta_id, entidad, entidad_id, resumen, carga, vence_en) "
                      "select %s, id, 'comercial.propuesta_precio', %s, 'Subir HUE-AA-30 10 %%', '{}', now() + interval '72 hours' "
                      "from ia.herramienta where codigo = 'proponer_precio' returning id", agente, propuesta)[0]
    return _api('administrador', 'admin-vta02@prueba.local', predio_id), propuesta, solicitud, precio_id, nuevo


def _estado_solicitud(solicitud):
    return _fila('select estado, resuelto_por is not null, motivo from ia.solicitud_aprobacion where id = %s', solicitud)


def test_vta_02_proponer_aprobar_cambio_precio_flujo_principal(vta_02):
    """VTA-02 · El administrador aprueba la propuesta: la base cierra el precio vigente, crea el nuevo y publica
    precio.aplicado; la solicitud de la bandeja queda ejecutada."""
    admin, propuesta, solicitud, precio_id, nuevo = vta_02
    r = admin.post(f'/api/v1/comercial/propuestas-precio/{propuesta}/aprobar/', {'comentario': 'De acuerdo'}, format='json')
    assert (r.status_code, r.data['estado'], r.data['revisado_por'] is not None, r.data['aplicada_en'] is not None) == \
        (200, 'aplicada', True, True), r.data
    assert _fila('select vigente_hasta is not null from comercial.precio_producto where id = %s', precio_id)[0]
    assert _fila('select precio_unitario from comercial.precio_producto where propuesta_precio_id = %s and vigente_hasta is null',
                 propuesta)[0] == nuevo
    assert _estado_solicitud(solicitud) == ('ejecutada', True, 'De acuerdo')
    assert _fila("select count(*) from nucleo.evento_salida where tipo_evento = 'precio.aplicado' and carga->>'precio' = %s",
                 str(nuevo))[0] == 1


def test_vta_02_rechazo_con_motivo(vta_02):
    """3a: el rechazo exige motivo; el precio no cambia y el motivo le llega al agente por el evento."""
    admin, propuesta, solicitud, precio_id, _ = vta_02
    assert admin.post(f'/api/v1/comercial/propuestas-precio/{propuesta}/rechazar/', {}, format='json').status_code == 400
    r = admin.post(f'/api/v1/comercial/propuestas-precio/{propuesta}/rechazar/', {'motivo': 'El mercado bajó'}, format='json')
    assert (r.status_code, r.data['estado'], r.data['comentario_revision']) == (200, 'rechazada', 'El mercado bajó'), r.data
    assert _fila('select vigente_hasta is null from comercial.precio_producto where id = %s', precio_id)[0]
    assert _estado_solicitud(solicitud) == ('rechazada', True, 'El mercado bajó')
    assert _fila("select carga->>'motivo' from nucleo.evento_salida where tipo_evento = 'comercial.propuesta_precio_rechazada' "
                 "and entidad_id = %s", propuesta)[0] == 'El mercado bajó'


def test_vta_02_vencida(vta_02):
    """3b: pasada su fecha no se decide; la tarea diaria (config/celery.py) la marca vencida."""
    admin, propuesta, _, precio_id, _ = vta_02
    _fila("update comercial.propuesta_precio set vence_en = now() - interval '1 hour' where id = %s returning id", propuesta)
    r = admin.post(f'/api/v1/comercial/propuestas-precio/{propuesta}/aprobar/')
    assert r.status_code == 400 and 'venció' in str(r.data['estado']), r.data
    assert _fila('select vigente_hasta is null from comercial.precio_producto where id = %s', precio_id)[0]
    from config.celery import app
    with connection.cursor() as cur:
        cur.execute(app.conf.beat_schedule['propuestas-vencidas']['args'][0])
    assert _fila('select estado from comercial.propuesta_precio where id = %s', propuesta)[0] == 'vencida'


def test_vta_02_estado_invalido_y_patch(vta_02):
    """Lo decidido no se vuelve a decidir, y la decisión no entra por PATCH del CRUD."""
    admin, propuesta, _, _, _ = vta_02
    r = admin.patch(f'/api/v1/comercial/propuestas-precio/{propuesta}/', {'estado': 'aplicada'}, format='json')
    assert r.status_code == 200 and r.data['estado'] == 'pendiente', r.data
    assert admin.post(f'/api/v1/comercial/propuestas-precio/{propuesta}/rechazar/', {'motivo': 'No'}, format='json').status_code == 200
    r = admin.post(f'/api/v1/comercial/propuestas-precio/{propuesta}/aprobar/')
    assert r.status_code == 400 and 'ya está rechazada' in str(r.data['estado']), r.data
    assert admin.post('/api/v1/comercial/propuestas-precio/999999999/aprobar/').status_code == 404


def test_vta_02_decide_quien_tiene_el_permiso(vta_02):
    """Solo el administrador decide; el vendedor recibe 403."""
    _, propuesta, _, _, _ = vta_02
    predio = _fila('select predio_id from comercial.propuesta_precio where id = %s', propuesta)[0]
    vendedor = _api('vendedor', 'vendedor-vta02@prueba.local', predio)
    assert vendedor.post(f'/api/v1/comercial/propuestas-precio/{propuesta}/aprobar/').status_code == 403
    assert vendedor.post(f'/api/v1/comercial/propuestas-precio/{propuesta}/rechazar/', {'motivo': 'x'}, format='json').status_code == 403


def _fila(sql, *params):
    with connection.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchone()


def _api(rol, correo, predio):
    """Cliente de API de una persona nueva con ese rol en la finca."""
    usuario = _fila("insert into nucleo.usuario (nombre_completo, correo, contrasena_hash) values ('Prueba VTA-03', %s, 'x') "
                    "returning id", correo)[0]
    _fila("insert into nucleo.usuario_rol (usuario_id, rol_id) select %s, id from nucleo.rol where codigo = %s returning id", usuario, rol)
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {emitir_tokens(get_user_model().objects.get(pk=usuario), predio)['acceso']}")
    return c


@pytest.fixture
def vta_03(en_finca):
    """Un vendedor, un cliente sin lista propia (usa PUBLICO) y 90 huevos HUE-AA-30 en dos lotes: 50 que vencen en 7
    días y 40 que vencen en 20. Fechas relativas a hoy, para que la prueba no caduque."""
    usuario_id, predio_id = _fila('select u.id, f.predio_id from nucleo.usuario u cross join lateral nucleo.predios_del_usuario(u.id) f '
                                  'order by 2, 1 limit 1')
    en_finca(predio=predio_id, usuario=usuario_id)
    producto, precio = _fila("select p.id, pp.precio_unitario from inventario.producto p join comercial.precio_producto pp "
                             "on pp.producto_id = p.id and pp.vigente_hasta is null join comercial.lista_precios l "
                             "on l.id = pp.lista_precios_id and l.codigo = 'PUBLICO' where p.sku = 'HUE-AA-30'")
    if _fila('select count(*) from inventario.lote_inventario l where l.producto_id = %s and inventario.puede_venderse(l)', producto)[0]:
        pytest.skip('La base local ya tiene huevos vendibles: el orden FEFO esperado no sería el de esta prueba')
    tercero = _fila("insert into terceros.tercero (tipo_persona, nombres, es_cliente) values ('natural', 'Cliente VTA-03', true) returning id")[0]
    cliente = _fila("insert into terceros.cliente (tercero_id, segmento) values (%s, 'tienda') returning id", tercero)[0]
    lotes = {}
    for codigo, edad, cantidad in (('PRB-HUE-A', 14, 50), ('PRB-HUE-B', 1, 40)):
        lotes[codigo] = _fila("insert into inventario.lote_inventario (producto_id, bodega_id, codigo_lote, origen, fecha_produccion, "
                              "cantidad_inicial, costo_unitario) values (%s, (select min(id) from inventario.bodega), %s, 'produccion', "
                              "current_date - %s, %s, 300) returning id", producto, codigo, edad, cantidad)[0]
    vendedor = _api('vendedor', 'vendedor-vta03@prueba.local', predio_id)
    pedido = vendedor.post('/api/v1/comercial/pedidos/', {'cliente': cliente, 'canal': 'whatsapp', 'numero': 'X-1', 'total': 1},
                           format='json')
    assert pedido.status_code == 201, pedido.data
    return vendedor, pedido.data, producto, precio, lotes, predio_id


def _linea(api, pedido, producto, cantidad):
    return api.post(f"/api/v1/comercial/pedidos/{pedido['id']}/lineas/", {'producto': producto, 'cantidad': cantidad}, format='json')


def _confirmar(api, pedido):
    return api.post(f"/api/v1/comercial/pedidos/{pedido['id']}/confirmar/")


def _reservas(pedido_id):
    with connection.cursor() as cur:
        cur.execute('select l.codigo_lote, r.cantidad, r.estado from comercial.reserva_lote r join comercial.pedido_detalle d '
                    'on d.id = r.pedido_detalle_id join inventario.lote_inventario l on l.id = r.lote_inventario_id '
                    'where d.pedido_id = %s order by r.id', [pedido_id])
        return [(c, int(q), e) for c, q, e in cur.fetchall()]


def test_vta_03_tomar_confirmar_pedido_flujo_principal(vta_03):
    """VTA-03 · Tomar y confirmar un pedido: nace en borrador como PED-<id> (el número y el total enviados se ignoran),
    la línea toma el precio vigente y al confirmar reserva por FEFO (50 del lote que vence antes y 10 del siguiente),
    congela el total y avisa por el outbox"""
    vendedor, pedido, producto, precio, _, _ = vta_03
    assert (pedido['numero'], pedido['estado'], Decimal(pedido['total'])) == (f"PED-{pedido['id']}", 'borrador', 0)
    linea = _linea(vendedor, pedido, producto, 60)
    assert linea.status_code == 201, linea.data
    assert Decimal(linea.data['precio_unitario']) == precio
    assert Decimal(linea.data['total_linea']) == 60 * precio
    r = _confirmar(vendedor, pedido)
    assert r.status_code == 200, r.data
    assert r.data['estado'] == 'confirmado'
    assert Decimal(r.data['total']) == 60 * precio
    assert _reservas(pedido['id']) == [('PRB-HUE-A', 50, 'reservada'), ('PRB-HUE-B', 10, 'reservada')]
    assert _fila("select count(*) from nucleo.evento_salida where tipo_evento = 'pedido.confirmado' and entidad_id = %s", pedido['id'])[0] == 1


def test_vta_03_inventario_insuficiente_no_deja_reservas(vta_03):
    """4a: con 90 vendibles no se confirman 100; el pedido sigue en borrador y no queda ninguna reserva a medias"""
    vendedor, pedido, producto, _, _, _ = vta_03
    _linea(vendedor, pedido, producto, 100)
    r = _confirmar(vendedor, pedido)
    assert (r.status_code, r.data['codigo']) == (422, 'regla_negocio')
    assert 'Inventario insuficiente' in r.data['detalle'] and 'faltan 10' in r.data['detalle']
    assert _reservas(pedido['id']) == []
    assert vendedor.get(f"/api/v1/comercial/pedidos/{pedido['id']}/").data['estado'] == 'borrador'


def test_vta_03_precio_cambiado_se_actualiza_editando_la_linea(vta_03):
    """4b: si el precio cambió después de tomar la línea, la base pide actualizarla; al editarla toma el precio nuevo"""
    vendedor, pedido, producto, precio, _, _ = vta_03
    linea = _linea(vendedor, pedido, producto, 10).data
    _fila("update comercial.precio_producto set vigente_hasta = now() where producto_id = %s and vigente_hasta is null "
          "returning id", producto)
    _fila("insert into comercial.precio_producto (lista_precios_id, producto_id, precio_unitario, vigente_desde, aprobado_por) "
          "select id, %s, %s, now(), nucleo.usuario_actual() from comercial.lista_precios where codigo = 'PUBLICO' returning id", producto, precio + 500)
    r = _confirmar(vendedor, pedido)
    assert r.status_code == 422 and 'antes de confirmar' in r.data['detalle']  # sin tildes: la base local las tiene dañadas
    e = vendedor.patch(f"/api/v1/comercial/pedidos/{pedido['id']}/lineas/{linea['id']}/", {'cantidad': 10}, format='json')
    assert e.status_code == 200, e.data
    assert Decimal(e.data['precio_unitario']) == precio + 500
    assert _confirmar(vendedor, pedido).status_code == 200


def test_vta_03_pedido_confirmado_no_se_cambia_ni_se_reconfirma(vta_03):
    """4c: confirmado, no se confirma otra vez ni se le agregan líneas ni se cambian sus datos"""
    vendedor, pedido, producto, _, _, _ = vta_03
    _linea(vendedor, pedido, producto, 5)
    assert _confirmar(vendedor, pedido).status_code == 200
    r = _confirmar(vendedor, pedido)
    assert r.status_code == 422 and 'no se puede confirmar' in r.data['detalle']
    assert _linea(vendedor, pedido, producto, 5).status_code == 400
    assert vendedor.patch(f"/api/v1/comercial/pedidos/{pedido['id']}/", {'canal': 'web'}, format='json').status_code == 400


def test_vta_03_cancelar_antes_de_despachar_libera_reservas(vta_03):
    """5a: al cancelar un pedido confirmado se liberan las reservas y el lote vuelve a tener sus 50 disponibles"""
    vendedor, pedido, producto, _, lotes, _ = vta_03
    _linea(vendedor, pedido, producto, 60)
    _confirmar(vendedor, pedido)
    r = vendedor.post(f"/api/v1/comercial/pedidos/{pedido['id']}/cancelar/")
    assert r.status_code == 200, r.data
    assert r.data['estado'] == 'cancelado'
    assert _reservas(pedido['id']) == [('PRB-HUE-A', 50, 'liberada'), ('PRB-HUE-B', 10, 'liberada')]
    assert _fila('select cantidad_disponible from inventario.lote_inventario where id = %s', lotes['PRB-HUE-A'])[0] == 50


def test_vta_03_sin_permiso_no_confirma(vta_03):
    """Confirmar y cancelar exigen comercial.confirmar_pedido (vendedor o administrador): el rol cliente recibe 403"""
    vendedor, pedido, producto, _, _, predio = vta_03
    _linea(vendedor, pedido, producto, 5)
    otro = _api('cliente', 'cliente-vta03@prueba.local', predio)
    assert _confirmar(otro, pedido).status_code == 403
    assert otro.post(f"/api/v1/comercial/pedidos/{pedido['id']}/cancelar/").status_code == 403


@pytest.mark.skip(reason='VTA-04: por construir')
def test_vta_04_vender_finca_feria_sin_conexion_flujo_principal():
    """VTA-04 · Vender en la finca o en la feria sin conexión"""


@pytest.fixture
def vta_05(vta_03):
    """El pedido de VTA-03 con 60 huevos confirmado: reservados 50 de PRB-HUE-A y 10 de PRB-HUE-B."""
    vendedor, pedido, producto, _, lotes, predio_id = vta_03
    _linea(vendedor, pedido, producto, 60)
    assert _confirmar(vendedor, pedido).status_code == 200
    return vendedor, pedido, lotes, predio_id


def _despachar(api, pedido, lotes=('PRB-HUE-A', 'PRB-HUE-B')):
    return api.post(f"/api/v1/comercial/pedidos/{pedido['id']}/despachar/", {'lotes': list(lotes), 'responsable': 'Conductor de prueba'},
                    format='json')


def _marcar(api, entrega, estado, **datos):
    return api.post(f'/api/v1/comercial/entregas/{entrega}/estado/', {'estado': estado, **datos}, format='json')


def test_vta_05_despachar_entregar_pedido_flujo_principal(vta_05):
    """VTA-05 · El operario escanea los dos lotes reservados y despacha: salen del kardex, queda la huella de cada lote y
    la entrega programada; el conductor la marca en ruta y entregada con la foto, y el pedido queda entregado"""
    vendedor, pedido, lotes, predio_id = vta_05
    operario = _api('operario_granja', 'operario-vta05@prueba.local', predio_id)
    r = _despachar(operario, pedido)
    assert r.status_code == 200, r.data
    assert (r.data['estado'], r.data['entrega']['estado']) == ('despachado', 'programada')
    assert [e for _, _, e in _reservas(pedido['id'])] == ['despachada', 'despachada']
    assert _fila("select sum(cantidad) from inventario.movimiento_inventario where tipo = 'salida_venta' and documento_tipo = 'pedido' "
                 "and documento_id = %s", pedido['id']) == (60,)
    assert _fila("select count(*) from comercial.huella_trazabilidad where lote_inventario_id = any(%s) and hecho = 'despachado'",
                 list(lotes.values())) == (2,)
    entrega = r.data['entrega']['id']
    assert _marcar(operario, entrega, 'en_ruta').data['fecha_salida'] is not None
    e = _marcar(operario, entrega, 'entregada', evidencia_url='https://fotos.local/entrega.jpg')
    assert (e.status_code, e.data['estado'], e.data['fecha_entrega'] is not None) == (200, 'entregada', True), e.data
    assert vendedor.get(f"/api/v1/comercial/pedidos/{pedido['id']}/").data['estado'] == 'entregado'
    assert _fila("select carga->>'entrega_id' from nucleo.evento_salida where tipo_evento = 'comercial.pedido_entregado' "
                 "and entidad_id = %s", pedido['id']) == (str(entrega),)


def test_vta_05_lote_distinto_al_reservado_no_sale(vta_05):
    """1a: si se escanea un lote que no está reservado o falta uno, no se despacha nada y se dice cuál"""
    vendedor, pedido, _, _ = vta_05
    r = _despachar(vendedor, pedido, ('PRB-HUE-A', 'PRB-OTRO'))
    assert r.status_code == 400 and 'Sobran: PRB-OTRO; faltan: PRB-HUE-B' in str(r.data['lotes']), r.data
    assert [e for _, _, e in _reservas(pedido['id'])] == ['reservada', 'reservada']


def test_vta_05_solo_sale_un_pedido_confirmado(vta_03):
    """Un pedido en borrador no se despacha: lo rechaza comercial.despachar_pedido()"""
    vendedor, pedido, _, _, _, _ = vta_03
    r = _despachar(vendedor, pedido)
    assert (r.status_code, r.data['codigo']) == (422, 'regla_negocio'), r.data


def test_vta_05_entrega_fallida_se_reprograma(vta_05):
    """3a: la entrega fallida exige el motivo; queda una entrega nueva programada para el mismo pedido, que sigue despachado"""
    vendedor, pedido, _, _ = vta_05
    entrega = _despachar(vendedor, pedido).data['entrega']['id']
    assert _marcar(vendedor, entrega, 'en_ruta').status_code == 200
    assert _marcar(vendedor, entrega, 'fallida').status_code == 422  # sin motivo: ck_entrega_cierre
    r = _marcar(vendedor, entrega, 'fallida', motivo_falla='Cliente ausente')
    assert (r.status_code, r.data['motivo_falla']) == (200, 'Cliente ausente'), r.data
    assert _fila("select count(*) filter (where estado = 'programada'), count(*) from comercial.entrega where pedido_id = %s",
                 pedido['id']) == (1, 2)
    assert vendedor.get(f"/api/v1/comercial/pedidos/{pedido['id']}/").data['estado'] == 'despachado'


def test_vta_05_entrega_sin_foto_o_fuera_de_orden(vta_05):
    """No se entrega sin foto o firma, ni se salta de programada a entregada, ni se cambia el estado por el CRUD"""
    vendedor, pedido, _, _ = vta_05
    entrega = _despachar(vendedor, pedido).data['entrega']['id']
    r = _marcar(vendedor, entrega, 'entregada', evidencia_url='https://fotos.local/x.jpg')
    assert r.status_code == 400 and 'programada no pasa a entregada' in str(r.data['estado']), r.data
    _marcar(vendedor, entrega, 'en_ruta')
    assert _marcar(vendedor, entrega, 'entregada').status_code == 422
    vendedor.patch(f'/api/v1/comercial/entregas/{entrega}/', {'estado': 'entregada'}, format='json')
    assert _fila('select estado from comercial.entrega where id = %s', entrega) == ('en_ruta',)


def test_vta_05_sin_permiso_de_despacho(vta_05):
    """Despacha quien tiene comercial.despachar_pedido (operario de granja, vendedor, administrador); un contador no"""
    _, pedido, _, predio_id = vta_05
    contador = _api('contador', 'contador-vta05@prueba.local', predio_id)
    assert _despachar(contador, pedido).status_code == 403


@pytest.fixture
def vta_06(vta_05):
    """El pedido de 60 huevos de VTA-05 (confirmado, de contado) y la resolución de facturación de la finca en parámetros:
    prefijo FPRB, del 1 al 2, vigente desde hace un mes."""
    vendedor, pedido, lotes, predio_id = vta_05
    _resolucion(predio_id)
    return vendedor, pedido, predio_id


def _resolucion(predio_id, hasta=2):
    """Resolución de facturación de la finca en parámetros: prefijo FPRB, del 1 al `hasta`, vigente desde hace un mes."""
    for clave, valor, tipo in (('factura_resolucion', '18764000000001', 'texto'), ('factura_prefijo', 'FPRB', 'texto'),
                               ('factura_desde', '1', 'entero'), ('factura_hasta', str(hasta), 'entero')):
        _fila("insert into nucleo.parametro (predio_id, clave, valor, tipo_dato, vigente_desde, vigente_hasta) "
              "values (%s, %s, %s, %s, current_date - 30, current_date + 335) returning id", predio_id, clave, valor, tipo)


def _facturar(api, pedido):
    return api.post(f"/api/v1/comercial/pedidos/{pedido['id']}/facturar/")


def _evento(tipo, entidad_id):
    return _fila('select count(*) from nucleo.evento_salida where tipo_evento = %s and entidad_id = %s', tipo, entidad_id)[0]


def test_vta_06_facturar_electronicamente_flujo_principal(vta_06):
    """VTA-06 · De punta a punta por la API: pedido tomado y confirmado (VTA-03), despachado y entregado (VTA-05),
    facturado con los precios congelados y el primer número de la resolución, aceptado por la DIAN con CUFE, XML y PDF,
    y pagado (VTA-07) hasta dejar el saldo en cero"""
    vendedor, pedido, predio_id = vta_06
    entrega = _despachar(vendedor, pedido).data['entrega']['id']
    _marcar(vendedor, entrega, 'en_ruta')
    assert _marcar(vendedor, entrega, 'entregada', evidencia_url='https://fotos.local/e.jpg').status_code == 200
    total = _fila('select total from comercial.pedido where id = %s', pedido['id'])[0]
    r = _facturar(vendedor, pedido)
    assert r.status_code == 201, r.data
    f = r.data
    assert (f['prefijo'], f['numero'], f['pedido'], Decimal(f['total']), Decimal(f['saldo'])) == ('FPRB', 1, pedido['id'], total, total)
    assert (f['estado_dian'], len(f['cufe']), f['pdf_url'].endswith('FPRB-1.pdf')) == ('aceptada', 96, True)
    assert (_evento('comercial.factura_emitida', f['id']), _evento('comercial.factura_aceptada', f['id'])) == (1, 1)
    contador = _api('contador', 'contador-vta06@prueba.local', predio_id)
    pago = vendedor.post('/api/v1/comercial/pagos/', {'pedido': pedido['id'], 'factura': f['id'], 'fecha': '2026-03-01T09:00:00-05:00',
                                                      'valor': str(total), 'medio': 'efectivo'}, format='json').data
    assert contador.post(f"/api/v1/comercial/pagos/{pago['id']}/confirmar/").status_code == 200
    assert vendedor.get(f"/api/v1/comercial/facturas/{f['id']}/").data['saldo'] == '0.00'


def test_vta_06_rechazo_de_la_dian_se_vuelve_a_facturar(vta_06, monkeypatch):
    """3a: la DIAN la rechaza: queda rechazada con el motivo, sin saldo, y se avisa; el pedido se vuelve a facturar con
    el siguiente número y esa queda aceptada"""
    vendedor, pedido, _ = vta_06
    _despachar(vendedor, pedido)
    monkeypatch.setattr(FacturadorSimulado, 'emitir', lambda self, f: {'estado': 'rechazada', 'motivo': 'NIT del adquiriente inválido'})
    r = _facturar(vendedor, pedido)
    assert (r.status_code, r.data['estado_dian'], r.data['motivo_rechazo'], r.data['saldo']) == \
        (201, 'rechazada', 'NIT del adquiriente inválido', '0.00'), r.data
    assert _evento('comercial.factura_rechazada', r.data['id']) == 1
    monkeypatch.undo()
    otra = _facturar(vendedor, pedido)
    assert (otra.status_code, otra.data['numero'], otra.data['estado_dian']) == (201, 2, 'aceptada'), otra.data


def test_vta_06_factura_emitida_no_se_edita_ni_cambia_de_estado(vta_06):
    """El CRUD de facturas es solo de consulta; en la base una factura emitida no cambia sus cifras, una aceptada no pasa
    a rechazada y no se factura dos veces el mismo pedido (migración 019)"""
    vendedor, pedido, _ = vta_06
    _despachar(vendedor, pedido)
    f = _facturar(vendedor, pedido).data
    assert vendedor.patch(f"/api/v1/comercial/facturas/{f['id']}/", {'total': '1'}, format='json').status_code == 405
    assert vendedor.post('/api/v1/comercial/facturas/', {}, format='json').status_code == 405
    for sql, mensaje in (("update comercial.factura set total = 1 where id = %s returning id", 'no se edita'),
                         ("update comercial.factura set estado_dian = 'rechazada', motivo_rechazo = 'x' where id = %s returning id",
                          'aceptada ante la DIAN no pasa a rechazada'),
                         ("update comercial.factura set cufe = 'otro' where id = %s returning id", 'no se edita')):
        with pytest.raises(Exception, match=mensaje), transaction.atomic():
            _fila(sql, f['id'])
    r = _facturar(vendedor, pedido)
    assert r.status_code == 422 and 'ya está facturado' in r.data['detalle'], r.data


def test_vta_06_solo_se_factura_un_pedido_despachado_o_de_contado(vta_03, vta_06):
    """Un borrador no se factura; un pedido a crédito confirmado tampoco hasta que se despache; uno de contado
    confirmado sí (venta de contado)"""
    vendedor, pedido, _ = vta_06
    r = _facturar(vendedor, pedido)
    assert r.status_code == 201, r.data  # contado y confirmado
    _, borrador, _, _, _, _ = vta_03
    otro = vendedor.post('/api/v1/comercial/pedidos/', {'cliente': borrador['cliente'], 'canal': 'whatsapp', 'forma_pago': 'credito'},
                         format='json').data
    r = _facturar(vendedor, otro)
    assert r.status_code == 422 and 'se factura despachado' in r.data['detalle'], r.data


def test_vta_06_sin_resolucion_vigente_o_rango_agotado(vta_06):
    """Sin resolución vigente no se factura; agotado el rango autorizado (1 a 2) tampoco"""
    vendedor, pedido, predio_id = vta_06
    _despachar(vendedor, pedido)
    _fila("update nucleo.parametro set vigente_hasta = current_date - 1 where predio_id = %s and clave like 'factura_%%' returning id", predio_id)
    r = _facturar(vendedor, pedido)
    assert r.status_code == 422 and 'resolución de facturación vigente' in r.data['detalle'], r.data
    _fila("update nucleo.parametro set vigente_hasta = null where predio_id = %s and clave like 'factura_%%' returning id", predio_id)
    _fila("insert into comercial.factura (prefijo, numero, cliente_id, fecha_emision, subtotal, iva, total, forma_pago) "
          "select 'FPRB', 2, cliente_id, now(), 0, 0, 0, 'contado' from comercial.pedido where id = %s returning id", pedido['id'])
    r = _facturar(vendedor, pedido)
    assert r.status_code == 422 and 'Se agotó el rango' in r.data['detalle'], r.data


def test_vta_06_factura_quien_tiene_el_permiso(vta_06):
    """Factura quien tiene comercial.facturar (administrador, contador, vendedor): un operario de granja no"""
    _, pedido, predio_id = vta_06
    operario = _api('operario_granja', 'operario-vta06@prueba.local', predio_id)
    assert _facturar(operario, pedido).status_code == 403


def test_vta_06_la_tarea_factura_los_despachados(vta_06):
    """La tarea programada (en la finca) factura los pedidos despachados sin factura y los envía a la DIAN; una segunda
    pasada no factura otra vez"""
    vendedor, pedido, _ = vta_06
    _despachar(vendedor, pedido)
    assert services.facturar_pendientes() >= 1
    assert _fila("select count(*), min(estado_dian) from comercial.factura where pedido_id = %s", pedido['id']) == (1, 'aceptada')
    services.facturar_pendientes()
    assert _fila('select count(*) from comercial.factura where pedido_id = %s', pedido['id']) == (1,)


@pytest.fixture
def vta_07(vta_05):
    """El pedido de 60 huevos de VTA-05, despachado por la API, con su factura a crédito ya vencida (el cliente queda
    bloqueado por mora) y un contador que confirma pagos."""
    vendedor, pedido, _, predio_id = vta_05
    assert _despachar(vendedor, pedido).status_code == 200
    total, cliente = _fila('select total, cliente_id from comercial.pedido where id = %s', pedido['id'])
    # Vencida desde febrero: se inserta en la base porque VTA-06 factura con fecha de hoy
    factura = _fila("insert into comercial.factura (prefijo, numero, pedido_id, cliente_id, fecha_emision, subtotal, iva, total, "
                    "forma_pago, fecha_vencimiento) values ('PRB', 7, %s, %s, '2026-01-05 10:00-05', %s, 0, %s, 'credito', '2026-02-05') "
                    "returning id", pedido['id'], cliente, total, total)[0]
    _fila('select comercial.actualizar_mora()')
    assert _bloqueado(cliente)
    contador = _api('contador', 'contador-vta07@prueba.local', predio_id)
    pago = {'pedido': pedido['id'], 'factura': factura, 'fecha': '2026-03-01T09:00:00-05:00', 'valor': str(total),
            'medio': 'transferencia', 'referencia': 'TRF-0001'}
    return vendedor, contador, pedido, factura, cliente, pago, total, predio_id


def _bloqueado(cliente):
    return _fila('select bloqueado_por_mora from terceros.cliente where id = %s', cliente)[0]


def _saldo(factura):
    return _fila('select saldo from comercial.factura where id = %s', factura)[0]


def test_vta_07_registrar_confirmar_pago_flujo_principal(vta_07):
    """VTA-07 · Por la API: pedido tomado y confirmado (VTA-03), despachado (VTA-05) y con su factura vencida; el
    vendedor registra el pago (nace pendiente aunque diga confirmado y no toca el saldo), el contador lo confirma, el
    saldo queda en cero y se le levanta al cliente el bloqueo por mora; 3a: al reversarlo el saldo vuelve, el cliente
    se bloquea otra vez y se avisa al vendedor"""
    vendedor, contador, _, factura, cliente, pago, total, _ = vta_07
    r = vendedor.post('/api/v1/comercial/pagos/', {**pago, 'estado': 'confirmado'}, format='json')
    assert (r.status_code, r.data['estado']) == (201, 'pendiente'), r.data
    assert _saldo(factura) == total
    c = contador.post(f"/api/v1/comercial/pagos/{r.data['id']}/confirmar/")
    assert (c.status_code, c.data['estado'], c.data['confirmado_por'] is not None) == (200, 'confirmado', True), c.data
    assert (_saldo(factura), _bloqueado(cliente)) == (0, False)
    v = contador.post(f"/api/v1/comercial/pagos/{r.data['id']}/reversar/", {'motivo': 'Transferencia devuelta por el banco'}, format='json')
    assert (v.status_code, v.data['estado']) == (200, 'reversado'), v.data
    assert (_saldo(factura), _bloqueado(cliente)) == (total, True)
    assert _fila("select carga->>'motivo' from nucleo.evento_salida where tipo_evento = 'comercial.pago_reversado' and entidad_id = %s",
                 r.data['id']) == ('Transferencia devuelta por el banco',)


def test_vta_07_pago_confirmado_no_se_edita_ni_cambia_de_estado(vta_07):
    """Lo confirmado no se edita por PATCH (el saldo dejaría de cuadrar: 422 de la base, migración 018), no se confirma
    ni reversa dos veces, un pendiente no se reversa y uno reversado no vuelve (400 del servicio); la base también
    rechaza el cambio de estado inválido si llega por otra vía"""
    vendedor, contador, _, factura, _, pago, total, _ = vta_07
    pendiente = vendedor.post('/api/v1/comercial/pagos/', {**pago, 'valor': '1000'}, format='json').data
    r = contador.post(f"/api/v1/comercial/pagos/{pendiente['id']}/reversar/", {'motivo': 'x'}, format='json')
    assert r.status_code == 400 and 'Solo se reversa un pago confirmado' in str(r.data['estado']), r.data
    with pytest.raises(Exception, match='pendiente no pasa a reversado'), transaction.atomic():
        _fila("update comercial.pago set estado = 'reversado' where id = %s returning id", pendiente['id'])
    assert contador.post(f"/api/v1/comercial/pagos/{pendiente['id']}/confirmar/").status_code == 200
    r = vendedor.patch(f"/api/v1/comercial/pagos/{pendiente['id']}/", {'valor': '5000'}, format='json')
    assert r.status_code == 422 and 'no se edita' in r.data['detalle'], r.data
    assert (_fila('select valor from comercial.pago where id = %s', pendiente['id'])[0], _saldo(factura)) == (1000, total - 1000)
    assert contador.post(f"/api/v1/comercial/pagos/{pendiente['id']}/confirmar/").status_code == 400
    assert contador.post(f"/api/v1/comercial/pagos/{pendiente['id']}/reversar/", {'motivo': 'x'}, format='json').status_code == 200
    assert contador.post(f"/api/v1/comercial/pagos/{pendiente['id']}/reversar/", {'motivo': 'x'}, format='json').status_code == 400
    assert contador.post(f"/api/v1/comercial/pagos/{pendiente['id']}/confirmar/").status_code == 400
    with pytest.raises(Exception, match='reversado no pasa a confirmado'), transaction.atomic():
        _fila("update comercial.pago set estado = 'confirmado' where id = %s returning id", pendiente['id'])
    assert _saldo(factura) == total
    assert _fila("select count(*) from nucleo.evento_salida where tipo_evento = 'comercial.pago_reversado' and entidad_id = %s",
                 pendiente['id']) == (1,)


def test_vta_07_pago_mayor_que_el_saldo(vta_07):
    """Un pago que supera el saldo de la factura no se confirma y el saldo no cambia"""
    vendedor, contador, _, factura, _, pago, total, _ = vta_07
    p = vendedor.post('/api/v1/comercial/pagos/', {**pago, 'valor': str(total + 1)}, format='json').data
    r = contador.post(f"/api/v1/comercial/pagos/{p['id']}/confirmar/")
    assert r.status_code == 422 and 'supera el saldo' in r.data['detalle'], r.data
    assert _saldo(factura) == total


def test_vta_07_confirma_quien_tiene_el_permiso(vta_07):
    """Confirmar y reversar exigen comercial.confirmar_pago (contador o administrador): el vendedor registra pero no
    confirma; 2a: la base tampoco deja que un agente confirme"""
    vendedor, _, _, _, _, pago, _, predio_id = vta_07
    p = vendedor.post('/api/v1/comercial/pagos/', pago, format='json').data
    assert vendedor.post(f"/api/v1/comercial/pagos/{p['id']}/confirmar/").status_code == 403
    assert vendedor.post(f"/api/v1/comercial/pagos/{p['id']}/reversar/", {'motivo': 'x'}, format='json').status_code == 403
    fijar(Contexto(usuario_id=_fila('select min(id) from nucleo.usuario')[0], predio_id=predio_id,
                   agente_id=_fila('select min(id) from ia.agente')[0]))
    with pytest.raises(Exception, match='Un agente no puede confirmar pagos'), transaction.atomic():
        _fila("update comercial.pago set estado = 'confirmado' where id = %s returning id", p['id'])


def _aviso(pedido, predio_id, estado='aprobado', valor='1000.00', transaccion='SIM-PED-1'):
    aviso = {'referencia': f"{predio_id}:{pedido['numero']}", 'estado': estado, 'id_transaccion': transaccion, 'valor': valor}
    return APIClient().post('/api/v1/pagos/webhook/', aviso, format='json', HTTP_X_PASARELA_FIRMA=PasarelaSimulada().firmar(aviso))


def test_vta_07_pago_en_linea_por_la_pasarela(vta_07):
    """1a: la pasarela avisa (webhook firmado) y el pago del pedido queda confirmado sin intervención, aplicado a su
    factura; un aviso repetido no crea otro pago y uno rechazado avisa al vendedor"""
    _, _, pedido, factura, _, _, total, predio_id = vta_07
    r = _aviso(pedido, predio_id)
    assert (r.status_code, r.data['estado']) == (200, 'confirmado'), r.data
    assert _aviso(pedido, predio_id).status_code == 200
    assert _fila('select count(*), sum(valor) from comercial.pago where pedido_id = %s', pedido['id']) == (1, 1000)
    assert _saldo(factura) == total - 1000
    r = _aviso(pedido, predio_id, estado='rechazado', transaccion='SIM-PED-2')
    assert (r.status_code, r.data['estado']) == (200, 'rechazado'), r.data
    assert _fila("select count(*) from nucleo.evento_salida where tipo_evento = 'comercial.pago_rechazado' and entidad_id = %s",
                 pedido['id']) == (1,)


@pytest.fixture
def vta_08(vta_03):
    """El cliente y los 90 huevos de VTA-03 con la función venta_credito encendida, la resolución de facturación y un
    contador que asigna crédito y confirma pagos. credito(activa) enciende o apaga la función."""
    vendedor, pedido, producto, precio, _, predio_id = vta_03

    def credito(activa):
        _fila("insert into nucleo.funcionalidad (predio_id, codigo, descripcion, fase, activa) "
              "values (nucleo.predio_actual(), 'venta_credito', 'Venta a crédito', 2, %s) "
              "on conflict (predio_id, codigo) do update set activa = excluded.activa returning id", activa)

    credito(True)
    _resolucion(predio_id)
    contador = _api('contador', 'contador-vta08@prueba.local', predio_id)
    return vendedor, contador, pedido, producto, precio, predio_id, credito


def _pedido_credito(api, cliente, producto, cantidad, pedido=None):
    """Un pedido a crédito con una línea (o el borrador dado, pasado a crédito). Devuelve el pedido."""
    if pedido:
        assert api.patch(f"/api/v1/comercial/pedidos/{pedido['id']}/", {'forma_pago': 'credito'}, format='json').status_code == 200
    else:
        pedido = api.post('/api/v1/comercial/pedidos/', {'cliente': cliente, 'canal': 'finca', 'forma_pago': 'credito'}, format='json').data
    assert _linea(api, pedido, producto, cantidad).status_code == 201
    return pedido


def _cupo(api, cliente, cupo, plazo=30):
    return api.patch(f'/api/v1/terceros/clientes/{cliente}/', {'cupo_credito': str(cupo), 'dias_plazo': plazo}, format='json')


def test_vta_08_vender_credito_controlar_cartera_flujo_principal(vta_08):
    """VTA-08 · De punta a punta por la API: el contador asigna cupo y plazo; el vendedor vende a crédito (VTA-03) y el
    cupo ya cuenta ese pedido antes de facturarlo (1a); se despacha (VTA-05), se factura con vencimiento a 30 días
    (VTA-06) y aparece en la cartera al día; pagada (VTA-07), la cartera queda en cero y el segundo pedido sí cabe"""
    vendedor, contador, primero, producto, precio, _, _ = vta_08
    cliente = primero['cliente']
    assert _cupo(contador, cliente, 60 * precio).status_code == 200
    _pedido_credito(vendedor, cliente, producto, 40, primero)
    assert _confirmar(vendedor, primero).status_code == 200
    segundo = _pedido_credito(vendedor, cliente, producto, 40)
    r = _confirmar(vendedor, segundo)
    assert r.status_code == 422 and 'Cupo de crédito insuficiente' in r.data['detalle'], r.data
    assert _despachar(vendedor, primero, ('PRB-HUE-A',)).status_code == 200
    f = _facturar(vendedor, primero).data
    assert (f['forma_pago'], f['fecha_vencimiento']) == ('credito', str(_fila("select current_date + 30")[0])), f
    c = vendedor.get('/api/v1/comercial/cartera/', {'cliente': cliente}).data
    assert ([x['factura_id'] for x in c['facturas']], c['resumen']['al_dia'], c['total']) == ([f['id']], 40 * precio, 40 * precio)
    assert _confirmar(vendedor, segundo).status_code == 422  # ahora lo cuenta por la factura
    pago = vendedor.post('/api/v1/comercial/pagos/', {'pedido': primero['id'], 'factura': f['id'], 'fecha': '2026-03-01T09:00:00-05:00',
                                                      'valor': f['total'], 'medio': 'transferencia'}, format='json').data
    assert contador.post(f"/api/v1/comercial/pagos/{pago['id']}/confirmar/").status_code == 200
    assert vendedor.get('/api/v1/comercial/cartera/', {'cliente': cliente}).data['total'] == 0
    assert _confirmar(vendedor, segundo).status_code == 200


def test_vta_08_mora_bloquea_el_credito_y_se_recuerda(vta_08):
    """3: con una factura vencida la tarea de mora bloquea al cliente; 1b: no compra a crédito pero sí de contado; 4: la
    tarea diaria recuerda la vencida y la que está por vencer, una sola vez cada una; 3a: pagada, se levanta el bloqueo"""
    vendedor, contador, pedido, producto, precio, _, _ = vta_08
    cliente = pedido['cliente']
    assert _cupo(contador, cliente, 100 * precio).status_code == 200
    vencida, por_vencer = (_fila("insert into comercial.factura (prefijo, numero, cliente_id, fecha_emision, subtotal, iva, total, forma_pago, "
                                 "fecha_vencimiento) values ('PRB', %s, %s, now() - interval '40 days', 1000, 0, 1000, 'credito', "
                                 "current_date + %s) returning id", n, cliente, dias)[0] for n, dias in ((8, -10), (9, 2)))
    _fila('select comercial.actualizar_mora()')
    assert vendedor.get(f'/api/v1/terceros/clientes/{cliente}/').data['bloqueado_por_mora'] is True
    c = vendedor.get('/api/v1/comercial/cartera/', {'cliente': cliente}).data
    assert ([(x['factura_id'], x['dias_mora'], x['edad']) for x in c['facturas']], c['resumen']['1_30']) == \
        ([(vencida, 10, '1_30'), (por_vencer, 0, 'al_dia')], 1000)
    credito = _pedido_credito(vendedor, cliente, producto, 5)
    r = _confirmar(vendedor, credito)
    assert r.status_code == 422 and 'no puede comprar a cr' in r.data['detalle'], r.data
    assert _linea(vendedor, pedido, producto, 5).status_code == 201 and _confirmar(vendedor, pedido).status_code == 200  # de contado
    assert _fila('select comercial.recordar_vencimientos()') == (2,)
    assert _fila('select comercial.recordar_vencimientos()') == (0,)
    assert _fila("select array_agg(carga->>'momento' order by entidad_id) from nucleo.evento_salida "
                 "where tipo_evento = 'comercial.recordatorio_cartera' and entidad_id in (%s, %s)", vencida, por_vencer) == (['vencida', 'antes'],)
    pago = vendedor.post('/api/v1/comercial/pagos/', {'factura': vencida, 'fecha': '2026-03-01T09:00:00-05:00', 'valor': '1000',
                                                      'medio': 'efectivo'}, format='json').data
    assert contador.post(f"/api/v1/comercial/pagos/{pago['id']}/confirmar/").status_code == 200
    assert vendedor.get(f'/api/v1/terceros/clientes/{cliente}/').data['bloqueado_por_mora'] is False


def test_vta_08_cupo_y_bloqueo_no_se_cambian_sin_permiso(vta_08):
    """Cupo y plazo los asigna quien tiene comercial.asignar_credito: el vendedor recibe 403 y nada cambia; el
    bloqueo por mora no se quita por PATCH (lo pone la base); la cartera la ve quien tiene comercial.ver_cartera"""
    vendedor, contador, pedido, _, _, predio_id, _ = vta_08
    cliente = pedido['cliente']
    assert _cupo(vendedor, cliente, 10 ** 9).status_code == 403
    _fila('update terceros.cliente set bloqueado_por_mora = true where id = %s returning id', cliente)
    r = vendedor.patch(f'/api/v1/terceros/clientes/{cliente}/', {'bloqueado_por_mora': False}, format='json')
    assert r.status_code == 200
    assert _fila('select cupo_credito, bloqueado_por_mora from terceros.cliente where id = %s', cliente) == (0, True)
    operario = _api('operario_granja', 'operario-vta08@prueba.local', predio_id)
    assert operario.get('/api/v1/comercial/cartera/').status_code == 403
    assert contador.get('/api/v1/comercial/cartera/', {'cliente': 'x'}).status_code == 400


def test_vta_08_sin_la_funcion_venta_credito(vta_08):
    """Con la función venta_credito apagada (así se instala) no se confirma un pedido a crédito ni hay cartera"""
    vendedor, contador, pedido, producto, precio, _, credito = vta_08
    assert _cupo(contador, pedido['cliente'], 100 * precio).status_code == 200
    credito(False)
    _pedido_credito(vendedor, pedido['cliente'], producto, 5, pedido)
    r = _confirmar(vendedor, pedido)
    assert r.status_code == 422 and 'venta_credito' in r.data['detalle'], r.data
    assert contador.get('/api/v1/comercial/cartera/').status_code == 422


@pytest.fixture
def vta_09(vta_03):
    """El cliente de VTA-03 con un pedido semanal de 30 huevos HUE-AA-30 que toca hoy.
    Devuelve (vendedor, recurrente, linea, activar) y activar(bool) enciende o apaga pedidos_recurrentes."""
    vendedor, pedido, producto, _, _, _ = vta_03

    def activar(activa):
        _fila("insert into nucleo.funcionalidad (predio_id, codigo, descripcion, fase, activa) "
              "values (nucleo.predio_actual(), 'pedidos_recurrentes', 'Pedidos recurrentes', 2, %s) "
              "on conflict (predio_id, codigo) do update set activa = excluded.activa returning id", activa)

    r = vendedor.post('/api/v1/comercial/pedidos-recurrente/', {'cliente': pedido['cliente'], 'frecuencia': 'semanal',
                      'proxima_fecha': str(_fila('select current_date')[0])}, format='json')
    assert r.status_code == 201, r.data
    linea = vendedor.post('/api/v1/comercial/pedidos-recurrente-detalle/', {'pedido_recurrente': r.data['id'], 'producto': producto,
                          'cantidad': '30'}, format='json')
    assert linea.status_code == 201, linea.data
    return vendedor, r.data['id'], linea.data['id'], activar


def test_vta_09_generar_pedidos_recurrentes_flujo_principal(vta_09):
    """VTA-09 · Con la función apagada la tarea no genera nada (2a); encendida crea el pedido del día en borrador con el
    precio vigente y corre la próxima fecha 7 días; el vendedor lo confirma (VTA-03) y repetir la tarea no lo duplica."""
    vendedor, recurrente, _, activar = vta_09
    activar(False)
    assert services.vta_09_generar_pedidos_recurrentes() == 0
    activar(True)
    assert services.vta_09_generar_pedidos_recurrentes() == 1
    pedido, estado = _fila('select id, estado from comercial.pedido where pedido_recurrente_id = %s', recurrente)
    assert estado == 'borrador'
    assert _fila('select cantidad, precio_unitario > 0 from comercial.pedido_detalle where pedido_id = %s', pedido) == (30, True)
    assert _fila('select proxima_fecha - current_date from comercial.pedido_recurrente where id = %s', recurrente) == (7,)
    r = _confirmar(vendedor, {'id': pedido})
    assert (r.status_code, r.data['estado']) == (200, 'confirmado'), r.data
    assert services.vta_09_generar_pedidos_recurrentes() == 0


def test_vta_09_linea_sin_precio_vigente(vta_09):
    """Un producto sin precio en la lista del cliente haría fallar la tarea de toda la finca: se rechaza al configurarlo."""
    vendedor, recurrente, linea, _ = vta_09
    sin_precio = _fila("select p.id from inventario.producto p where not exists (select 1 from comercial.precio_producto pp "
                       "join comercial.lista_precios l on l.id = pp.lista_precios_id and l.codigo = 'PUBLICO' "
                       "where pp.producto_id = p.id and pp.vigente_hasta is null) limit 1")
    assert sin_precio, 'La base no tiene un producto sin precio para la prueba'
    r = vendedor.post('/api/v1/comercial/pedidos-recurrente-detalle/', {'pedido_recurrente': recurrente, 'producto': sin_precio[0],
                      'cantidad': '5'}, format='json')
    assert r.status_code == 400 and 'no tiene precio vigente' in str(r.data['producto']), r.data
    r = vendedor.patch(f'/api/v1/comercial/pedidos-recurrente-detalle/{linea}/', {'producto': sin_precio[0]}, format='json')
    assert r.status_code == 400, r.data
    assert vendedor.patch(f'/api/v1/comercial/pedidos-recurrente-detalle/{linea}/', {'cantidad': '40'}, format='json').status_code == 200


@pytest.fixture
def vta_10(vta_07):
    """La factura vencida de VTA-07 (cliente bloqueado por mora) y un documento soporte del vecino por el mismo valor
    más $1.000. Devuelve (vendedor, contador, factura, cliente, total, permuta, activar)."""
    vendedor, contador, _, factura, cliente, _, total, _ = vta_07
    tercero = _fila("insert into terceros.tercero (tipo_persona, nombres, es_proveedor) values ('natural', 'Vecino VTA-10', true) "
                    "returning id")[0]
    proveedor = _fila("insert into terceros.proveedor (tercero_id, categoria) values (%s, 'otro') returning id", tercero)[0]
    soporte = _fila("insert into compras.documento_soporte (proveedor_id, prefijo, numero, fecha, descripcion, total) "
                    "values (%s, 'DSPRB', 1, current_date, 'Bultos de abono a cambio de huevo', %s) returning id", proveedor, total + 1000)[0]

    def activar(activa):
        _fila("insert into nucleo.funcionalidad (predio_id, codigo, descripcion, fase, activa) "
              "values (nucleo.predio_actual(), 'permuta', 'Permuta', 2, %s) "
              "on conflict (predio_id, codigo) do update set activa = excluded.activa returning id", activa)

    activar(True)
    permuta = {'factura': factura, 'documento_soporte': soporte, 'valor_compensado': str(total), 'acuerdo': 'Abono por huevo'}
    return vendedor, contador, factura, cliente, total, permuta, activar


def test_vta_10_registrar_permuta_flujo_principal(vta_10):
    """VTA-10 · El contador compensa la factura con el documento soporte: la base crea el pago confirmado de compensación,
    la factura queda en cero, el cliente sale de la mora y se publica comercial.permuta_registrada para la contabilidad."""
    _, contador, factura, cliente, total, permuta, _ = vta_10
    r = contador.post('/api/v1/comercial/permutas/', permuta, format='json')
    assert (r.status_code, r.data['registrado_por'] is not None) == (201, True), r.data
    assert _fila("select estado, valor from comercial.pago where factura_id = %s and medio = 'compensacion_permuta'", factura) == \
        ('confirmado', total)
    assert _fila('select saldo from comercial.factura where id = %s', factura) == (0,)
    assert not _bloqueado(cliente)
    assert _evento('comercial.permuta_registrada', r.data['id']) == 1


def test_vta_10_alternos_y_permiso(vta_10):
    """2a: más que el saldo de la factura o lo disponible del soporte se rechaza (422); apagada no se registra; la permuta
    no se edita, su compensación no se reversa y solo registra quien tiene comercial.registrar_permuta."""
    vendedor, contador, factura, _, total, permuta, activar = vta_10
    url = '/api/v1/comercial/permutas/'
    r = contador.post(url, {**permuta, 'valor_compensado': str(total + 1)}, format='json')
    assert r.status_code == 422 and 'supera' in r.data['detalle'], r.data
    assert vendedor.post(url, permuta, format='json').status_code == 403
    activar(False)
    assert contador.post(url, permuta, format='json').status_code == 422
    activar(True)
    p = contador.post(url, {**permuta, 'valor_compensado': '1000'}, format='json').data['id']
    assert contador.patch(f'{url}{p}/', {'acuerdo': 'Otro'}, format='json').status_code == 400
    pago = _fila("select id from comercial.pago where factura_id = %s and medio = 'compensacion_permuta'", factura)[0]
    r = contador.post(f'/api/v1/comercial/pagos/{pago}/reversar/', {'motivo': 'error'}, format='json')
    assert r.status_code == 400 and 'no se reversa' in str(r.data['medio']), r.data
    assert _fila('select saldo from comercial.factura where id = %s', factura) == (total - 1000,)


def test_vta_11_consultar_trazabilidad_lote_flujo_principal(vta_12):
    """VTA-11 · El cliente escanea el QR (sin sesión): ve el producto, las fechas, los hechos del lote y que la cadena está
    íntegra, sin datos de clientes. El administrador ve además el contenido de cada huella y a qué pedido y cliente llegó."""
    admin, lote, predio_id = vta_12
    r = APIClient().get(f'/api/v1/publico/trazabilidad/{predio_id}.{lote}/')
    assert r.status_code == 200, r.data
    assert (r.data['lote']['codigo_lote'], r.data['hechos'], r.data['cadena_integra']) == ('PRB-HUE-A', ['lote_creado', 'despachado'], True)
    assert 'destinos' not in r.data and 'Cliente VTA-03' not in str(r.data)
    r = admin.get(f'/api/v1/comercial/trazabilidad/{lote}/')
    assert r.status_code == 200, r.data
    assert [(d['cliente'], d['cantidad'], d['estado_reserva']) for d in r.data['destinos']] == [('Cliente VTA-03', 50, 'despachada')]
    assert r.data['hechos'][1]['contenido']['cantidad'] == 50 and r.data['cadena_integra']


def test_vta_11_lote_inexistente_y_permiso(vta_12):
    """1a: código inexistente o mal formado responde 404; la consulta interna exige comercial.ver_trazabilidad."""
    _, lote, predio_id = vta_12
    publico = APIClient()
    for codigo in (f'{predio_id}.999999999', f'{predio_id}.PRB-HUE-A', 'sin-finca'):
        assert publico.get(f'/api/v1/publico/trazabilidad/{codigo}/').status_code == 404, codigo
    vendedor = _api('vendedor', 'vendedor-vta11@prueba.local', predio_id)
    assert vendedor.get(f'/api/v1/comercial/trazabilidad/{lote}/').status_code == 403
    assert publico.get(f'/api/v1/comercial/trazabilidad/{lote}/').status_code == 401


@pytest.fixture
def vta_12(vta_05):
    """El pedido de VTA-05 despachado (50 huevos de PRB-HUE-A al cliente) y un administrador con la API.
    Devuelve (admin, lote PRB-HUE-A, predio_id)."""
    vendedor, pedido, lotes, predio_id = vta_05
    assert _despachar(vendedor, pedido).status_code == 200
    return _api('administrador', 'admin-vta12@prueba.local', predio_id), lotes['PRB-HUE-A'], predio_id


def _retirar(api, lote, motivo='Sospecha de salmonela'):
    return api.post('/api/v1/comercial/retiros-lote/', {'lote_inventario': lote, 'motivo': motivo}, format='json')


def test_vta_12_retirar_lote_mercado_flujo_principal(vta_12):
    """VTA-12 · El administrador abre el retiro: la base bloquea el lote y crea un aviso por cliente con lo recibido; sale
    un aviso de servicio por cliente. Se registra el aviso y lo devuelto, el retiro pasa a clientes_avisados y se cierra."""
    admin, lote, _ = vta_12
    r = _retirar(admin, lote)
    assert (r.status_code, r.data['estado'], r.data['abierto_por'] is not None) == (201, 'abierto', True), r.data
    retiro = r.data['id']
    assert _fila("select count(*) from inventario.bloqueo_lote where lote_inventario_id = %s and motivo = 'retiro' "
                 "and decision = 'pendiente'", lote)[0] == 1
    avisos = admin.get(f'/api/v1/comercial/retiros-lote/{retiro}/avisos/').data['results']
    assert [Decimal(a['cantidad']) for a in avisos] == [50], avisos
    aviso = avisos[0]['id']
    assert _fila("select carga->>'tipo_mensaje' from nucleo.evento_salida where tipo_evento = 'comercial.aviso_retiro' "
                 "and entidad_id = %s", aviso)[0] == 'servicio'
    r = admin.patch(f'/api/v1/comercial/retiros-lote/{retiro}/avisos/{aviso}/', {'medio_aviso': 'llamada', 'cantidad_devuelta': '20'},
                    format='json')
    assert (r.status_code, r.data['avisado_en'] is not None) == (200, True), r.data
    assert admin.get(f'/api/v1/comercial/retiros-lote/{retiro}/').data['estado'] == 'clientes_avisados'
    r = admin.post(f'/api/v1/comercial/retiros-lote/{retiro}/cerrar/')
    assert (r.status_code, r.data['estado'], r.data['cerrado_en'] is not None) == (200, 'cerrado', True), r.data
    assert _fila("select carga->>'devuelto' from nucleo.evento_salida where tipo_evento = 'comercial.retiro_cerrado' "
                 "and entidad_id = %s", retiro)[0] == '20.00'


def test_vta_12_alternos_y_estado_invalido(vta_12):
    """No se cierra con clientes sin avisar, no se abren dos retiros del mismo lote, no se devuelve más de lo recibido,
    el retiro y sus avisos no se crean ni editan por el CRUD y lo cerrado no cambia."""
    admin, lote, _ = vta_12
    retiro = _retirar(admin, lote).data['id']
    r = admin.post(f'/api/v1/comercial/retiros-lote/{retiro}/cerrar/')
    assert r.status_code == 400 and 'Faltan 1 clientes' in str(r.data['estado']), r.data
    r = _retirar(admin, lote)
    assert r.status_code == 400 and 'ya tiene un retiro abierto' in str(r.data['lote_inventario']), r.data
    aviso = admin.get(f'/api/v1/comercial/retiros-lote/{retiro}/avisos/').data['results'][0]['id']
    url = f'/api/v1/comercial/retiros-lote/{retiro}/avisos/{aviso}/'
    assert admin.patch(url, {'medio_aviso': 'visita', 'cantidad_devuelta': '51'}, format='json').status_code == 400
    assert admin.patch(f'/api/v1/comercial/retiros-lote/{retiro}/', {'motivo': 'Otro'}, format='json').status_code == 400
    assert admin.post('/api/v1/comercial/retiros-aviso/', {'medio_aviso': 'correo'}, format='json').status_code == 400
    assert admin.patch(url, {'medio_aviso': 'visita'}, format='json').status_code == 200
    assert admin.post(f'/api/v1/comercial/retiros-lote/{retiro}/cerrar/').status_code == 200
    r = admin.patch(url, {'cantidad_devuelta': '5'}, format='json')
    assert r.status_code == 400 and 'ya está cerrado' in str(r.data['estado']), r.data
    assert admin.post(f'/api/v1/comercial/retiros-lote/{retiro}/cerrar/').status_code == 400
    assert admin.post('/api/v1/comercial/retiros-lote/999999999/cerrar/').status_code == 404


def test_vta_12_retira_quien_tiene_el_permiso(vta_12):
    """El vendedor consulta los retiros pero no abre, avisa ni cierra (403)."""
    admin, lote, predio = vta_12
    retiro = _retirar(admin, lote).data['id']
    vendedor = _api('vendedor', 'vendedor-vta12@prueba.local', predio)
    assert vendedor.get('/api/v1/comercial/retiros-lote/').status_code == 200
    assert _retirar(vendedor, lote).status_code == 403
    assert vendedor.post(f'/api/v1/comercial/retiros-lote/{retiro}/cerrar/').status_code == 403
    aviso = admin.get(f'/api/v1/comercial/retiros-lote/{retiro}/avisos/').data['results'][0]['id']
    assert vendedor.patch(f'/api/v1/comercial/retiros-lote/{retiro}/avisos/{aviso}/', {'medio_aviso': 'llamada'},
                          format='json').status_code == 403
