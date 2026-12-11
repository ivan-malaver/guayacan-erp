"""Pruebas de aceptación de los casos de uso de activos.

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
    usuario = _fila("insert into nucleo.usuario (nombre_completo, correo, contrasena_hash) values ('Prueba ACT', %s, 'x') "
                    "returning id", correo)[0]
    _fila("insert into nucleo.usuario_rol (usuario_id, rol_id) select %s, id from nucleo.rol where codigo = %s returning id", usuario, rol)
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {emitir_tokens(get_user_model().objects.get(pk=usuario), predio)['acceso']}")
    return c


@pytest.fixture
def act(en_finca):
    """Personas con la API (administrador, encargado, operario, contador, vendedor) y la guadañadora PRB-GUA (1.200.000,
    12 meses, comprada hace dos meses) con su plan de cambio de aceite cada 50 horas. Devuelve un diccionario."""
    usuario_id, predio_id = _fila('select u.id, f.predio_id from nucleo.usuario u cross join lateral nucleo.predios_del_usuario(u.id) f '
                                  'order by 2, 1 limit 1')
    en_finca(predio=predio_id, usuario=usuario_id)
    api = {rol: _api(rol, f'{rol}-act@prueba.local', predio_id)
           for rol in ('administrador', 'encargado_finca', 'operario_granja', 'contador', 'vendedor')}
    compra = _fila("select (date_trunc('month', current_date) - interval '2 months')::date")[0].isoformat()
    r = api['administrador'].post('/api/v1/activos/activos/', {'codigo': 'PRB-GUA', 'nombre': 'Guadañadora de prueba', 'tipo': 'maquinaria',
                                  'valor_compra': '1200000', 'vida_util_meses': 12, 'fecha_compra': compra}, format='json')
    assert r.status_code == 201, r.data
    plan = api['administrador'].post('/api/v1/activos/planes-mantenimiento/', {'activo': r.data['id'], 'nombre': 'Cambio de aceite',
                                     'frecuencia_tipo': 'horas', 'frecuencia_valor': '50'}, format='json')
    assert plan.status_code == 201, plan.data
    return {**api, 'activo': r.data, 'plan': plan.data}


def test_act_01_registrar_activo_hoja_vida_flujo_principal(act):
    """ACT-01 de punta a punta: el administrador registró el activo con valor, vida útil y su plan por horas (fixture);
    lo consulta cualquiera de la finca. 1a: dado de baja deja de depreciarse y no vuelve a operar (422)."""
    activo = act['activo']
    assert (activo['estado'], activo['horometro']) == ('operativo', '0.0')
    assert act['vendedor'].get(f"/api/v1/activos/planes-mantenimiento/{act['plan']['id']}/").data['frecuencia_valor'] == '50.0'
    url = f"/api/v1/activos/activos/{activo['id']}/"
    assert act['administrador'].patch(url, {'estado': 'dado_de_baja'}, format='json').status_code == 200
    assert _fila('select activos.depreciar_mes(current_date)')[0] == 0
    assert act['administrador'].patch(url, {'estado': 'operativo'}, format='json').status_code == 422


def test_act_01_alternos_y_permisos(act):
    """Un activo que se deprecia sin vida útil o con residual mayor que el valor: 422; código repetido: 409. Solo el
    administrador escribe activos y planes: 403."""
    admin = act['administrador']
    base = {'nombre': 'Bomba de prueba', 'tipo': 'bomba', 'valor_compra': '800000', 'fecha_compra': '2026-01-15'}
    assert admin.post('/api/v1/activos/activos/', {**base, 'codigo': 'PRB-B1'}, format='json').status_code == 422
    assert admin.post('/api/v1/activos/activos/', {**base, 'codigo': 'PRB-B1', 'vida_util_meses': 60, 'valor_residual': '900000'},
                      format='json').status_code == 422
    assert admin.post('/api/v1/activos/activos/', {**base, 'codigo': 'PRB-GUA', 'vida_util_meses': 60}, format='json').status_code == 409
    assert act['encargado_finca'].post('/api/v1/activos/activos/', {**base, 'codigo': 'PRB-B2', 'vida_util_meses': 60},
                                       format='json').status_code == 403
    assert act['encargado_finca'].post('/api/v1/activos/planes-mantenimiento/', {'activo': act['activo']['id'], 'nombre': 'Engrase',
                                       'frecuencia_tipo': 'dias', 'frecuencia_valor': '30'}, format='json').status_code == 403


def _uso(cliente, act, **datos):
    return cliente.post('/api/v1/activos/usos-activo/', {'activo': act['activo']['id'], 'fecha': '2026-12-01', **datos}, format='json')


def test_act_02_registrar_uso_activo_flujo_principal(act):
    """ACT-02 de punta a punta: el operario registra 30 y 25 horas de uso; la base las suma al horómetro (55)."""
    assert _uso(act['operario_granja'], act, horas='30').status_code == 201
    assert _uso(act['operario_granja'], act, horas='25', combustible_litros='4').status_code == 201
    assert act['operario_granja'].get(f"/api/v1/activos/activos/{act['activo']['id']}/").data['horometro'] == '55.0'


def test_act_02_alternos_y_permisos(act):
    """Sin horas ni kilómetros o sobre un activo dañado: 422; un uso no se edita (PATCH: 422); el vendedor no registra
    uso (403)."""
    operario = act['operario_granja']
    assert _uso(operario, act).status_code == 422
    uso = _uso(operario, act, horas='2').data['id']
    assert operario.patch(f'/api/v1/activos/usos-activo/{uso}/', {'horas': '20'}, format='json').status_code == 422
    assert _uso(act['vendedor'], act, horas='1').status_code == 403
    act['administrador'].patch(f"/api/v1/activos/activos/{act['activo']['id']}/", {'estado': 'danado'}, format='json')
    assert _uso(operario, act, horas='1').status_code == 422


@pytest.fixture
def act_03(act):
    """La guadañadora con 60 horas (el plan de 50 venció) y un lote de 20 kg de cal a $500 como repuesto en bodega.
    Devuelve (act, lote)."""
    assert _uso(act['operario_granja'], act, horas='60').status_code == 201
    producto, bodega = _fila("select (select id from inventario.producto where sku = 'CAL-AGR'), (select id from inventario.bodega where codigo = 'B01')")
    lote = act['administrador'].post('/api/v1/inventario/lotes-inventario/', {'producto': producto, 'bodega': bodega, 'origen': 'compra',
                                     'fecha_produccion': '2026-12-01', 'cantidad_inicial': '20', 'costo_unitario': '500'}, format='json')
    assert lote.status_code == 201, lote.data
    return act, lote.data


def _repuesto(cliente, orden, lote, cantidad):
    return cliente.post(f'/api/v1/activos/ordenes-trabajo/{orden}/repuestos/', {'producto': lote['producto'], 'cantidad': cantidad}, format='json')


def test_act_03_generar_cerrar_ordenes_mantenimiento_flujo_principal(act_03):
    """ACT-03 de punta a punta: el encargado genera las órdenes (lo mismo que la tarea de la noche) -> una preventiva con
    su tarea de origen orden_trabajo; generar otra vez no la duplica (1a). El operario registra 2 kg de repuesto: sale
    del kardex (3a) y suma $1.000 a la orden. El encargado la cierra con la mano de obra: el plan reinicia en 60 horas y
    se publica activos.orden_cerrada."""
    act, lote = act_03
    encargado = act['encargado_finca']
    r = encargado.post('/api/v1/activos/ordenes-trabajo/generar/', {}, format='json')
    assert r.status_code == 200 and len(r.data) == 1, r.data
    orden = r.data[0]
    assert (orden['tipo'], orden['plan'], orden['estado']) == ('preventivo', act['plan']['id'], 'abierta')
    assert _fila('select origen from personal.tarea where id = %s', orden['tarea'])[0] == 'orden_trabajo'
    assert encargado.post('/api/v1/activos/ordenes-trabajo/generar/', {}, format='json').data == []
    r = _repuesto(act['operario_granja'], orden['id'], lote, '2')
    assert r.status_code == 201 and r.data['movimiento'] is not None, r.data
    assert float(act['operario_granja'].get(f"/api/v1/inventario/lotes-inventario/{lote['id']}/").data['cantidad_disponible']) == 18
    r = encargado.post(f"/api/v1/activos/ordenes-trabajo/{orden['id']}/cerrar/", {'costo_mano_obra': '20000'}, format='json')
    assert (r.status_code, r.data['estado'], r.data['costo_repuestos'], r.data['costo_mano_obra']) == (200, 'cerrada', '1000.00', '20000.00'), r.data
    assert act['vendedor'].get(f"/api/v1/activos/planes-mantenimiento/{act['plan']['id']}/").data['ultima_lectura'] == '60.0'
    assert _fila("select count(*) from nucleo.evento_salida where tipo_evento = 'activos.orden_cerrada' and entidad_id = %s", orden['id'])[0] == 1


def test_act_03_alternos(act_03):
    """La correctiva hecha a mano también llega como tarea (prioridad alta). Más repuesto que el disponible: 422; una
    orden cerrada no recibe repuestos, no se vuelve a cerrar ni se edita: 422."""
    act, lote = act_03
    encargado = act['encargado_finca']
    r = encargado.post('/api/v1/activos/ordenes-trabajo/', {'activo': act['activo']['id'], 'tipo': 'correctivo',
                       'descripcion': 'Cambiar la cuchilla rota'}, format='json')
    assert r.status_code == 201 and r.data['tarea'] is not None, r.data
    assert _fila('select prioridad from personal.tarea where id = %s', r.data['tarea'])[0] == 'alta'
    orden = r.data['id']
    assert _repuesto(act['operario_granja'], orden, lote, '50').status_code == 422
    assert encargado.post(f'/api/v1/activos/ordenes-trabajo/{orden}/cerrar/', {}, format='json').status_code == 200
    assert _repuesto(act['operario_granja'], orden, lote, '1').status_code == 422
    assert encargado.post(f'/api/v1/activos/ordenes-trabajo/{orden}/cerrar/', {}, format='json').status_code == 422
    assert encargado.patch(f'/api/v1/activos/ordenes-trabajo/{orden}/', {'descripcion': 'Otra'}, format='json').status_code == 422


def test_act_03_permisos(act_03):
    """Generar, abrir y cerrar exigen activos.gestionar_mantenimiento (el operario no: 403); los repuestos,
    activos.registrar_uso (el vendedor no: 403)."""
    act, lote = act_03
    assert act['operario_granja'].post('/api/v1/activos/ordenes-trabajo/generar/', {}, format='json').status_code == 403
    orden = act['encargado_finca'].post('/api/v1/activos/ordenes-trabajo/generar/', {}, format='json').data[0]['id']
    assert _repuesto(act['vendedor'], orden, lote, '1').status_code == 403
    assert act['operario_granja'].post(f'/api/v1/activos/ordenes-trabajo/{orden}/cerrar/', {}, format='json').status_code == 403


def test_act_04_depreciar_activos_mes_flujo_principal(act):
    """ACT-04 de punta a punta: el contador deprecia el mes -> 1.200.000 / 12 = 100.000 y el comprobante DEP-AAAAMM en
    borrador con el gasto 5160 contra la depreciación acumulada 1592, cuadrado; 1a el mismo mes otra vez no hace nada."""
    contador = act['contador']
    r = contador.post(f"/api/v1/activos/depreciar/?mes={_fila('select current_date')[0].isoformat()}")
    assert r.status_code == 200 and r.data['total'] == 100000 and r.data['comprobante'], r.data
    assert _fila('select numero, estado from finanzas.comprobante where id = %s', r.data['comprobante']) == \
        (f"DEP-{r.data['mes'].strftime('%Y%m')}", 'borrador')
    assert _fila("select string_agg(c.codigo || ':' || (m.debito - m.credito)::int, ',' order by c.codigo) from finanzas.movimiento_contable m "
                 "join finanzas.cuenta_contable c on c.id = m.cuenta_id where m.comprobante_id = %s", r.data['comprobante'])[0] == \
        '1592:-100000,5160:100000'
    r = contador.post(f"/api/v1/activos/depreciar/?mes={_fila('select current_date')[0].isoformat()}")
    assert (r.data['total'], r.data['comprobante']) == (100000, None), r.data


def test_act_04_alternos_y_permisos(act):
    """Sin mes o con un mes inválido: 400; depreciar exige activos.depreciar (administrador, contador): el encargado no (403)."""
    assert act['contador'].post('/api/v1/activos/depreciar/').status_code == 400
    assert act['contador'].post('/api/v1/activos/depreciar/?mes=2026-13-01').status_code == 400
    assert act['encargado_finca'].post('/api/v1/activos/depreciar/?mes=2026-12-01').status_code == 403


@pytest.fixture
def act_05(act):
    """Un trabajador activo de la finca. Devuelve (act, empleado)."""
    tercero = _fila("insert into terceros.tercero (tipo_persona, nombres) values ('natural', 'Trabajador ACT') returning id")[0]
    empleado = _fila("insert into terceros.empleado (tercero_id, cargo, tipo_vinculacion, fecha_ingreso) "
                     "values (%s, 'operario', 'jornal', '2026-01-01') returning id", tercero)[0]
    return act, empleado


def _asignar(cliente, act, empleado):
    return cliente.post('/api/v1/personal/asignaciones-equipo/', {'activo': act['activo']['id'], 'empleado': empleado,
                        'estado_entrega': 'bueno'}, format='json')


def test_act_05_asignar_equipo_trabajador_flujo_principal(act_05):
    """ACT-05 de punta a punta: el encargado entrega la guadañadora (la hora la pone la base); al devolverla registra el
    estado y queda cerrada; ya puede entregarse a otro."""
    act, empleado = act_05
    encargado = act['encargado_finca']
    r = _asignar(encargado, act, empleado)
    assert r.status_code == 201 and r.data['entregado_en'] and r.data['devuelto_en'] is None, r.data
    r = encargado.patch(f"/api/v1/personal/asignaciones-equipo/{r.data['id']}/", {'estado_devolucion': 'bueno'}, format='json')
    assert r.status_code == 200 and r.data['devuelto_en'] is not None, r.data
    assert _asignar(encargado, act, empleado).status_code == 201


def test_act_05_alternos_y_permisos(act_05):
    """Una segunda entrega con la asignación abierta: 409. 3a devuelto en mal estado: el activo queda dañado con su orden
    correctiva, y ya no se entrega (422); la devolución no se registra dos veces (422). El operario no asigna (403)."""
    act, empleado = act_05
    encargado = act['encargado_finca']
    asignacion = _asignar(encargado, act, empleado).data['id']
    assert _asignar(encargado, act, empleado).status_code == 409
    url = f'/api/v1/personal/asignaciones-equipo/{asignacion}/'
    assert encargado.patch(url, {'estado_devolucion': 'malo'}, format='json').status_code == 200
    assert act['vendedor'].get(f"/api/v1/activos/activos/{act['activo']['id']}/").data['estado'] == 'danado'
    assert _fila("select count(*) from activos.orden_trabajo where activo_id = %s and tipo = 'correctivo'", act['activo']['id'])[0] == 1
    assert encargado.patch(url, {'estado_devolucion': 'bueno'}, format='json').status_code == 422
    assert _asignar(encargado, act, empleado).status_code == 422
    assert _asignar(act['operario_granja'], act, empleado).status_code == 403
