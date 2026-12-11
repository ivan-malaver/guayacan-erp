"""Pruebas de aceptación de los casos de uso de compras.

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
    usuario = _fila("insert into nucleo.usuario (nombre_completo, correo, contrasena_hash) values ('Prueba CMP', %s, 'x') "
                    "returning id", correo)[0]
    _fila("insert into nucleo.usuario_rol (usuario_id, rol_id) select %s, id from nucleo.rol where codigo = %s returning id", usuario, rol)
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {emitir_tokens(get_user_model().objects.get(pk=usuario), predio)['acceso']}")
    return c


@pytest.fixture
def cmp(en_finca):
    """Personas con la API (administrador, encargado, operario, contador, vendedor), un proveedor y los productos de compra
    CON-POS (concentrado, perecedero) y CAL-AGR (cal). Devuelve un diccionario."""
    usuario_id, predio_id = _fila('select u.id, f.predio_id from nucleo.usuario u cross join lateral nucleo.predios_del_usuario(u.id) f '
                                  'order by 2, 1 limit 1')
    en_finca(predio=predio_id, usuario=usuario_id)
    tercero = _fila("insert into terceros.tercero (tipo_persona, nombres, es_proveedor) values ('natural', 'Agroinsumos CMP', true) "
                    'returning id')[0]
    proveedor = _fila("insert into terceros.proveedor (tercero_id, categoria) values (%s, 'otro') returning id", tercero)[0]
    concentrado, cal, bodega = _fila("select (select id from inventario.producto where sku = 'CON-POS'), "
                                     "(select id from inventario.producto where sku = 'CAL-AGR'), "
                                     "(select id from inventario.bodega where codigo = 'B01')")
    api = {rol: _api(rol, f'{rol}-cmp@prueba.local', predio_id)
           for rol in ('administrador', 'encargado_finca', 'operario_granja', 'contador', 'vendedor')}
    return {**api, 'proveedor': proveedor, 'concentrado': concentrado, 'cal': cal, 'bodega': bodega}


def _hoy(dias=0):
    return _fila('select current_date + %s', dias)[0].isoformat()


def test_cmp_01_registrar_cotizaciones_precios_mercado_flujo_principal(cmp):
    """CMP-01 de punta a punta: el administrador registra dos cotizaciones del concentrado (una de proveedor registrado y
    otra de un almacén por nombre) y el precio de referencia de Corabastos; la comparación muestra la mejor cotización
    vigente frente al mercado y la diferencia en porcentaje. Todos consultan."""
    admin = cmp['administrador']
    cot = {'producto': cmp['concentrado'], 'fecha': _hoy(), 'vigente_hasta': _hoy(15), 'fuente': 'telefono'}
    assert admin.post('/api/v1/compras/cotizaciones-proveedor/', {**cot, 'proveedor': cmp['proveedor'], 'precio_unitario': '98000'},
                      format='json').status_code == 201
    r = admin.post('/api/v1/compras/cotizaciones-proveedor/', {**cot, 'nombre_proveedor': 'Almacén El Campo', 'precio_unitario': '95000'},
                   format='json')
    assert r.status_code == 201, r.data
    r = admin.post('/api/v1/compras/precios-mercado/', {'producto': cmp['concentrado'], 'mercado': 'Corabastos', 'fecha': _hoy(),
                   'precio_minimo': '90000', 'precio_maximo': '110000', 'precio_promedio': '100000', 'unidad': 'bulto'}, format='json')
    assert r.status_code == 201, r.data
    r = cmp['vendedor'].get('/api/v1/compras/comparacion-precios/', {'producto': cmp['concentrado']})
    assert r.status_code == 200 and len(r.data) == 1, r.data
    fila = r.data[0]
    assert (fila['cotizaciones_vigentes'], fila['mejor_precio'], fila['mejor_proveedor']) == (2, 95000, 'Almacén El Campo')
    assert (fila['mercado'], fila['precio_mercado'], float(fila['diferencia_pct'])) == ('Corabastos', 100000, -5.0)


def test_cmp_01_alternos_y_permisos(cmp):
    """Cotización sin proveedor ni nombre, que vence antes de su fecha o tomada de la web sin enlace: 422; precio de
    mercado fuera de su rango: 422 (2a: no se inventan precios sin fuente). Solo el administrador escribe: 403."""
    admin = cmp['administrador']
    cot = {'producto': cmp['concentrado'], 'fecha': _hoy(), 'precio_unitario': '98000', 'fuente': 'telefono'}
    assert admin.post('/api/v1/compras/cotizaciones-proveedor/', cot, format='json').status_code == 422
    assert admin.post('/api/v1/compras/cotizaciones-proveedor/', {**cot, 'proveedor': cmp['proveedor'], 'vigente_hasta': _hoy(-1)},
                      format='json').status_code == 422
    r = admin.post('/api/v1/compras/cotizaciones-proveedor/', {**cot, 'proveedor': cmp['proveedor'], 'fuente': 'web'}, format='json')
    assert r.status_code == 422 and 'enlace' in str(r.data), r.data
    assert admin.post('/api/v1/compras/cotizaciones-proveedor/', {**cot, 'proveedor': cmp['proveedor'], 'fuente': 'web',
                      'fuente_url': 'https://almacen.example/concentrado'}, format='json').status_code == 201
    assert admin.post('/api/v1/compras/precios-mercado/', {'producto': cmp['concentrado'], 'mercado': 'SIPSA', 'fecha': _hoy(),
                      'precio_minimo': '120000', 'precio_promedio': '100000', 'unidad': 'bulto'}, format='json').status_code == 422
    assert cmp['encargado_finca'].post('/api/v1/compras/cotizaciones-proveedor/', {**cot, 'proveedor': cmp['proveedor']},
                                       format='json').status_code == 403
    assert cmp['vendedor'].get('/api/v1/compras/cotizaciones-proveedor/').status_code == 200


def _orden(cliente, cmp, lineas=((('concentrado', '10', '95000')), ('cal', '50', '800'))):
    """Crea la orden de borrador con sus líneas (producto, cantidad, precio). Devuelve el id."""
    r = cliente.post('/api/v1/compras/ordenes-compra/', {'proveedor': cmp['proveedor']}, format='json')
    assert r.status_code == 201, r.data
    for producto, cantidad, precio in lineas:
        assert cliente.post(f"/api/v1/compras/ordenes-compra/{r.data['id']}/lineas/", {'producto': cmp[producto], 'cantidad': cantidad,
                            'precio_unitario': precio}, format='json').status_code == 201
    return r.data['id']


def test_cmp_02_crear_aprobar_orden_compra_flujo_principal(cmp):
    """CMP-02 de punta a punta: el encargado crea la orden en borrador (la base pone OC-AAAA-n, fecha de hoy y el total
    de las líneas); el administrador la aprueba, queda quién aprobó y se publica compras.orden_aprobada para enviarla."""
    orden = _orden(cmp['encargado_finca'], cmp)
    r = cmp['encargado_finca'].get(f'/api/v1/compras/ordenes-compra/{orden}/')
    assert r.data['numero'].startswith('OC-') and (r.data['estado'], r.data['total']) == ('borrador', '990000.00'), r.data
    r = cmp['administrador'].post(f'/api/v1/compras/ordenes-compra/{orden}/aprobar/')
    assert (r.status_code, r.data['estado'], r.data['aprobado_por'] is not None) == (200, 'aprobada', True), r.data
    assert _fila("select count(*) from nucleo.evento_salida where tipo_evento = 'compras.orden_aprobada' and entidad_id = %s", orden)[0] == 1


def test_cmp_02_alternos(cmp):
    """2a rechazo: se anula con motivo (sin motivo: 400); una orden sin líneas no se aprueba: 422; aprobada ya no cambia
    sus líneas ni su proveedor (PATCH: 422) ni se vuelve a aprobar: 422; anulada no cambia: 422."""
    admin = cmp['administrador']
    vacia = admin.post('/api/v1/compras/ordenes-compra/', {'proveedor': cmp['proveedor']}, format='json').data['id']
    assert admin.post(f'/api/v1/compras/ordenes-compra/{vacia}/aprobar/').status_code == 422
    assert admin.post(f'/api/v1/compras/ordenes-compra/{vacia}/anular/', {}, format='json').status_code == 400
    r = admin.post(f'/api/v1/compras/ordenes-compra/{vacia}/anular/', {'motivo': 'El proveedor subió el precio'}, format='json')
    assert (r.status_code, r.data['estado'], r.data['motivo_anulacion']) == (200, 'anulada', 'El proveedor subió el precio'), r.data
    assert admin.post(f'/api/v1/compras/ordenes-compra/{vacia}/aprobar/').status_code == 422
    orden = _orden(admin, cmp)
    assert admin.post(f'/api/v1/compras/ordenes-compra/{orden}/aprobar/').status_code == 200
    assert admin.post(f'/api/v1/compras/ordenes-compra/{orden}/aprobar/').status_code == 422
    assert admin.post(f'/api/v1/compras/ordenes-compra/{orden}/lineas/', {'producto': cmp['cal'], 'cantidad': '1', 'precio_unitario': '1'},
                      format='json').status_code == 422
    assert admin.patch(f'/api/v1/compras/ordenes-compra/{orden}/', {'fecha': _hoy(1)}, format='json').status_code == 422


def test_cmp_02_permisos(cmp):
    """Crear exige compras.crear_orden (el vendedor no: 403); aprobar y anular exigen compras.aprobar_orden (el encargado
    no: 403)."""
    assert cmp['vendedor'].post('/api/v1/compras/ordenes-compra/', {'proveedor': cmp['proveedor']}, format='json').status_code == 403
    orden = _orden(cmp['encargado_finca'], cmp)
    assert cmp['encargado_finca'].post(f'/api/v1/compras/ordenes-compra/{orden}/aprobar/').status_code == 403
    assert cmp['encargado_finca'].post(f'/api/v1/compras/ordenes-compra/{orden}/anular/', {'motivo': 'x'}, format='json').status_code == 403


@pytest.fixture
def cmp_03(cmp):
    """Orden aprobada: 10 bultos de concentrado a $95.000 y 50 kg de cal a $800. Devuelve (orden, {producto: línea})."""
    orden = _orden(cmp['administrador'], cmp)
    assert cmp['administrador'].post(f'/api/v1/compras/ordenes-compra/{orden}/aprobar/').status_code == 200
    lineas = cmp['operario_granja'].get(f'/api/v1/compras/ordenes-compra/{orden}/lineas/').data['results']
    return orden, {('concentrado' if d['producto'] == cmp['concentrado'] else 'cal'): d['id'] for d in lineas}


def _recibir(cliente, orden, *lineas):
    return cliente.post(f'/api/v1/compras/ordenes-compra/{orden}/recibir/', {'lineas': list(lineas)}, format='json')


def test_cmp_03_recibir_compra_bodega_flujo_principal(cmp, cmp_03):
    """CMP-03 de punta a punta: llegan 6 bultos y toda la cal -> dos lotes de compra con el costo pactado, kardex y
    etiqueta (INV-02); la orden queda parcial (1a) y se publica compras.compra_recibida con el valor; llegan los 4 que
    faltaban y la orden queda recibida."""
    orden, linea = cmp_03
    operario = cmp['operario_granja']
    r = _recibir(operario, orden, {'linea': linea['concentrado'], 'cantidad': '6', 'bodega': cmp['bodega']},
                 {'linea': linea['cal'], 'cantidad': '50', 'bodega': cmp['bodega']})
    assert (r.status_code, r.data['estado'], len(r.data['lotes'])) == (200, 'parcial', 2), r.data
    lote = operario.get(f"/api/v1/inventario/lotes-inventario/{r.data['lotes'][0]}/").data
    assert (lote['origen'], lote['costo_unitario'], float(lote['cantidad_disponible']), lote['etiqueta'] is not None) == \
        ('compra', '95000.00', 6, True)
    assert _fila("select carga->>'valor' from nucleo.evento_salida where tipo_evento = 'compras.compra_recibida' and entidad_id = %s",
                 orden)[0] == '610000.00'
    r = _recibir(operario, orden, {'linea': linea['concentrado'], 'cantidad': '4', 'bodega': cmp['bodega']})
    assert (r.status_code, r.data['estado']) == (200, 'recibida'), r.data


def test_cmp_03_alternos(cmp, cmp_03):
    """1b producto en mal estado: la línea se rechaza con observación (sin ella: 422) y la orden queda recibida con lo
    demás. Más de lo pedido o recibir una orden en borrador o ya recibida: 422 (todo o nada); una línea de otra orden o
    sin bodega: 400."""
    orden, linea = cmp_03
    operario = cmp['operario_granja']
    assert _recibir(operario, orden, {'linea': linea['concentrado'], 'cantidad': '11', 'bodega': cmp['bodega']}).status_code == 422
    assert _recibir(operario, orden, {'linea': linea['cal'], 'cantidad': '5'}).status_code == 400
    assert _recibir(operario, orden, {'linea': 999999, 'cantidad': '1', 'bodega': cmp['bodega']}).status_code == 400
    assert _recibir(operario, orden, {'linea': linea['cal'], 'rechazar': True}).status_code == 422
    r = _recibir(operario, orden, {'linea': linea['cal'], 'cantidad': '50', 'bodega': cmp['bodega']},
                 {'linea': linea['concentrado'], 'rechazar': True, 'observacion': 'Bultos mojados'})
    assert (r.status_code, r.data['estado'], len(r.data['lotes'])) == (200, 'recibida', 1), r.data
    assert _recibir(operario, orden, {'linea': linea['cal'], 'cantidad': '1', 'bodega': cmp['bodega']}).status_code == 422
    borrador = _orden(cmp['administrador'], cmp, lineas=[('cal', '1', '800')])
    linea_borrador = operario.get(f'/api/v1/compras/ordenes-compra/{borrador}/lineas/').data['results'][0]['id']
    assert _recibir(operario, borrador, {'linea': linea_borrador, 'cantidad': '1', 'bodega': cmp['bodega']}).status_code == 422


def test_cmp_03_permisos(cmp, cmp_03):
    """Recibir exige compras.recibir_compra (administrador, encargado, operario): el vendedor no (403)."""
    orden, linea = cmp_03
    assert _recibir(cmp['vendedor'], orden, {'linea': linea['cal'], 'cantidad': '1', 'bodega': cmp['bodega']}).status_code == 403


def _soporte(cliente, cmp, **datos):
    return cliente.post('/api/v1/compras/documentos-soporte/', {'proveedor': cmp['proveedor'], 'descripcion': 'Bultos de abono de un vecino',
                        'total': '300000', **datos}, format='json')


def test_cmp_04_emitir_documento_soporte_electronico_flujo_principal(cmp):
    """CMP-04 de punta a punta: el contador genera el documento soporte de la compra (la base pone DS-n y la fecha) y lo
    transmite: la DIAN lo acepta, se guardan CUDS y XML y se publica compras.documento_soporte_aceptado. Aceptado ya no
    cambia ni se reenvía: 422."""
    contador = cmp['contador']
    r = _soporte(contador, cmp)
    assert (r.status_code, r.data['prefijo'], r.data['estado_dian']) == (201, 'DS', 'pendiente'), r.data
    otro = _soporte(contador, cmp).data
    assert otro['numero'] == r.data['numero'] + 1
    r = contador.post(f"/api/v1/compras/documentos-soporte/{r.data['id']}/transmitir/")
    assert (r.status_code, r.data['estado_dian'], len(r.data['cuds']), r.data['xml_url'] is not None) == (200, 'aceptado', 96, True), r.data
    assert _fila("select count(*) from nucleo.evento_salida where tipo_evento = 'compras.documento_soporte_aceptado' and entidad_id = %s",
                 r.data['id'])[0] == 1
    assert contador.patch(f"/api/v1/compras/documentos-soporte/{r.data['id']}/", {'total': '1'}, format='json').status_code == 422
    assert contador.post(f"/api/v1/compras/documentos-soporte/{r.data['id']}/transmitir/").status_code == 422


def test_cmp_04_rechazo_dian_y_reenvio(cmp, monkeypatch):
    """2a: la DIAN lo rechaza -> queda rechazado con el motivo; el contador corrige y lo reenvía y queda aceptado. Un
    documento de otro proveedor que el de la orden: 422."""
    from apps.compras import services
    from guayacan.facturador import FacturadorSimulado

    class Rechaza(FacturadorSimulado):
        def emitir_soporte(self, documento):
            return {'estado': 'rechazado', 'motivo': 'Falta el NIT del vendedor'}

    contador = cmp['contador']
    ds = _soporte(contador, cmp).data['id']
    monkeypatch.setattr(services, 'facturador', Rechaza)
    r = contador.post(f'/api/v1/compras/documentos-soporte/{ds}/transmitir/')
    assert (r.status_code, r.data['estado_dian'], r.data['motivo_rechazo']) == (200, 'rechazado', 'Falta el NIT del vendedor'), r.data
    assert contador.patch(f'/api/v1/compras/documentos-soporte/{ds}/', {'descripcion': 'Corregido'}, format='json').status_code == 200
    monkeypatch.setattr(services, 'facturador', FacturadorSimulado)
    r = contador.post(f'/api/v1/compras/documentos-soporte/{ds}/transmitir/')
    assert (r.data['estado_dian'], r.data['motivo_rechazo']) == ('aceptado', None), r.data
    orden = _orden(cmp['administrador'], cmp, lineas=[('cal', '1', '800')])
    tercero = _fila("insert into terceros.tercero (tipo_persona, nombres, es_proveedor) values ('natural', 'Otro CMP', true) returning id")[0]
    distinto = _fila("insert into terceros.proveedor (tercero_id, categoria) values (%s, 'otro') returning id", tercero)[0]
    assert _soporte(contador, cmp, proveedor=distinto, orden_compra=orden).status_code == 422


def test_cmp_04_permisos(cmp):
    """Generar y transmitir exigen compras.emitir_documento_soporte (administrador, contador): el operario no (403)."""
    assert _soporte(cmp['operario_granja'], cmp).status_code == 403
    ds = _soporte(cmp['administrador'], cmp).data['id']
    assert cmp['operario_granja'].post(f'/api/v1/compras/documentos-soporte/{ds}/transmitir/').status_code == 403
