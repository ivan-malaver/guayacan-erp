"""Pruebas de aceptación de los casos de uso de finanzas.

Cada función es la prueba del flujo principal de un caso de uso. Están marcadas con @pytest.mark.skip
(«saltar») porque el caso aún no está construido. Al construirlo:
1. Quite la línea @pytest.mark.skip.
2. Escriba la prueba del flujo principal y agregue una por cada flujo alterno de la especificación.
3. Corra pytest desde la carpeta backend (necesita la base cargada; ver INSTALAR.md)."""
import pytest
from django.contrib.auth import get_user_model
from django.db import IntegrityError, connection, transaction
from rest_framework.test import APIClient

from guayacan.autenticacion import emitir_tokens
from guayacan.contexto import Contexto, fijar


def _fila(sql, *params):
    with connection.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchone()


def _api(rol, correo, predio):
    """Cliente de API de una persona nueva con ese rol en la finca."""
    usuario = _fila("insert into nucleo.usuario (nombre_completo, correo, contrasena_hash) values ('Prueba FIN-02', %s, 'x') "
                    "returning id", correo)[0]
    _fila("insert into nucleo.usuario_rol (usuario_id, rol_id) select %s, id from nucleo.rol where codigo = %s returning id", usuario, rol)
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {emitir_tokens(get_user_model().objects.get(pk=usuario), predio)['acceso']}")
    return c


@pytest.fixture
def fin_02(en_finca):
    """Un contador y el periodo contable de hoy abierto en la finca. Fechas relativas a hoy, para que no caduque."""
    usuario_id, predio_id = _fila('select u.id, f.predio_id from nucleo.usuario u cross join lateral nucleo.predios_del_usuario(u.id) f '
                                  'order by 2, 1 limit 1')
    en_finca(predio=predio_id, usuario=usuario_id)
    _fila("insert into finanzas.periodo_contable (anio, mes) values (extract(year from current_date), extract(month from current_date)) "
          "on conflict do nothing returning id")
    _fila("update finanzas.periodo_contable set estado = 'abierto' where anio = extract(year from current_date) "
          "and mes = extract(month from current_date) returning id")
    return _api('contador', 'contador-fin02@prueba.local', predio_id), predio_id


def _comprobante(api, debito=1170000, credito=1170000, fecha=None, contra='4120'):
    """Borrador RC-FIN02 por la API con dos líneas: caja (1105) al débito y ventas (4120, o contra) al crédito."""
    c = api.post('/api/v1/finanzas/comprobantes/', {'tipo': 'ingreso', 'numero': 'RC-FIN02', 'descripcion': 'Venta de contado',
                                                    'fecha': fecha or str(_fila('select current_date')[0])}, format='json')
    assert c.status_code == 201, c.data
    for cuenta, d, k in (('1105', debito, 0), (contra, 0, credito)):
        m = api.post(f"/api/v1/finanzas/comprobantes/{c.data['id']}/movimientos/",
                     {'cuenta': _fila('select id from finanzas.cuenta_contable where codigo = %s', cuenta)[0], 'debito': d, 'credito': k},
                     format='json')
        assert m.status_code == 201, m.data
    return c.data


def _contabilizar(api, comprobante):
    return api.post(f"/api/v1/finanzas/comprobantes/{comprobante['id']}/contabilizar/")


def test_fin_02_contabilizar_comprobante_flujo_principal(fin_02):
    """FIN-02 de punta a punta por la API: borrador con dos líneas cuadradas -> contabilizar -> la base marca quién y
    cuándo, y se publica finanzas.comprobante_contabilizado"""
    contador, _ = fin_02
    comprobante = _comprobante(contador)
    r = _contabilizar(contador, comprobante)
    assert (r.status_code, r.data['estado']) == (200, 'contabilizado'), r.data
    assert r.data['contabilizado_en'] and r.data['aprobado_por'] is not None
    assert _fila("select count(*) from nucleo.evento_salida where tipo_evento = 'finanzas.comprobante_contabilizado' "
                 "and entidad_id = %s", comprobante['id'])[0] == 1


def test_fin_02_descuadrado_no_se_contabiliza(fin_02):
    """2a: débitos distintos de créditos -> 422 y el comprobante sigue en borrador para corregirlo"""
    contador, _ = fin_02
    comprobante = _comprobante(contador, credito=1100000)
    r = _contabilizar(contador, comprobante)
    assert r.status_code == 422 and 'descuadrado' in r.data['detalle'], r.data
    assert contador.get(f"/api/v1/finanzas/comprobantes/{comprobante['id']}/").data['estado'] == 'borrador'


def test_fin_02_periodo_cerrado_o_inexistente(fin_02):
    """3a: la fecha cae en un periodo que no existe (o está cerrado) -> 422"""
    contador, _ = fin_02
    r = _contabilizar(contador, _comprobante(contador, fecha='2020-01-15'))
    assert r.status_code == 422 and 'cerrado o no existe' in r.data['detalle'], r.data


def test_fin_02_estado_invalido_y_contabilizado_inmutable(fin_02):
    """Contabilizar dos veces -> 400; el estado no se cambia por el CRUD y un movimiento contabilizado no se edita -> 422"""
    contador, _ = fin_02
    comprobante = _comprobante(contador)
    assert contador.patch(f"/api/v1/finanzas/comprobantes/{comprobante['id']}/", {'estado': 'contabilizado'},
                          format='json').data['estado'] == 'borrador'
    assert _contabilizar(contador, comprobante).status_code == 200
    assert _contabilizar(contador, comprobante).status_code == 400
    movimiento = contador.get(f"/api/v1/finanzas/comprobantes/{comprobante['id']}/movimientos/").data['results'][0]
    r = contador.patch(f"/api/v1/finanzas/comprobantes/{comprobante['id']}/movimientos/{movimiento['id']}/", {'debito': 1},
                       format='json')
    assert r.status_code == 422 and 'nota contable' in r.data['detalle'], r.data


def test_fin_02_contabiliza_quien_tiene_el_permiso(fin_02):
    """Contabilizar exige finanzas.contabilizar (contador o administrador): el vendedor recibe 403; la base tampoco deja
    que el asistente contable (agente) contabilice"""
    contador, predio_id = fin_02
    comprobante = _comprobante(contador)
    assert _contabilizar(_api('vendedor', 'vendedor-fin02@prueba.local', predio_id), comprobante).status_code == 403
    fijar(Contexto(usuario_id=_fila('select min(id) from nucleo.usuario')[0], predio_id=predio_id,
                   agente_id=_fila("select id from ia.agente where codigo = 'asistente_contable'")[0]))
    with pytest.raises(Exception, match='Un agente de IA no puede contabilizar'), transaction.atomic():
        _fila("update finanzas.comprobante set estado = 'contabilizado' where id = %s returning id", comprobante['id'])


def _anular(api, comprobante, motivo='Se registró dos veces'):
    return api.post(f"/api/v1/finanzas/comprobantes/{comprobante['id']}/anular/", {'motivo': motivo}, format='json')


def test_fin_03_anular_comprobante_registrar_nota_flujo_principal(fin_02):
    """FIN-03 de punta a punta por la API: contabilizado -> anular con motivo -> queda anulado con su motivo, se publica
    finanzas.comprobante_anulado y ya no se toca; la nota que corrige es un nota_contable con origen en el corregido"""
    contador, _ = fin_02
    comprobante = _comprobante(contador)
    assert _contabilizar(contador, comprobante).status_code == 200
    r = _anular(contador, comprobante)
    assert (r.status_code, r.data['estado'], r.data['motivo_anulacion']) == (200, 'anulado', 'Se registró dos veces'), r.data
    assert _fila("select carga->>'estaba' from nucleo.evento_salida where tipo_evento = 'finanzas.comprobante_anulado' "
                 "and entidad_id = %s", comprobante['id']) == ('contabilizado',)
    assert _anular(contador, comprobante).status_code == 400
    e = contador.patch(f"/api/v1/finanzas/comprobantes/{comprobante['id']}/", {'descripcion': 'otra'}, format='json')
    assert e.status_code == 422 and 'anulado' in e.data['detalle'], e.data
    nota = contador.post('/api/v1/finanzas/comprobantes/', {'tipo': 'nota_contable', 'numero': 'NC-FIN03', 'descripcion': 'Corrige RC-FIN02',
                                                           'fecha': comprobante['fecha'], 'origen_tabla': 'finanzas.comprobante',
                                                           'origen_id': comprobante['id']}, format='json')
    assert nota.status_code == 201, nota.data


def test_fin_03_descarta_un_borrador(fin_02):
    """Un borrador que no se va a usar se anula con motivo (no hay DELETE en la API)"""
    contador, _ = fin_02
    r = _anular(contador, _comprobante(contador, credito=1))
    assert (r.status_code, r.data['estado'], r.data['contabilizado_en']) == (200, 'anulado', None), r.data


def test_fin_03_sin_motivo_rechazado(fin_02):
    """2a: sin motivo -> 400 en la API; la base también lo rechaza (motivo en blanco) y el comprobante no cambia"""
    contador, _ = fin_02
    comprobante = _comprobante(contador)
    assert _anular(contador, comprobante, motivo='').status_code == 400
    with pytest.raises(Exception, match='Indique el motivo'), transaction.atomic():
        _fila("update finanzas.comprobante set estado = 'anulado', motivo_anulacion = '  ' where id = %s returning id", comprobante['id'])
    assert contador.get(f"/api/v1/finanzas/comprobantes/{comprobante['id']}/").data['estado'] == 'borrador'


def test_fin_03_periodo_cerrado(fin_02):
    """Precondición: periodo abierto. Con el mes cerrado no se anula -> 422 y sigue contabilizado"""
    contador, _ = fin_02
    comprobante = _comprobante(contador)
    assert _contabilizar(contador, comprobante).status_code == 200
    _fila("update finanzas.periodo_contable set estado = 'cerrado' where anio = extract(year from current_date) "
          "and mes = extract(month from current_date) returning id")
    r = _anular(contador, comprobante)
    assert r.status_code == 422 and 'cerrado o no existe' in r.data['detalle'], r.data
    assert contador.get(f"/api/v1/finanzas/comprobantes/{comprobante['id']}/").data['estado'] == 'contabilizado'


def test_fin_03_anula_quien_tiene_el_permiso(fin_02):
    """Anular exige finanzas.anular_comprobante (contador o administrador): el vendedor recibe 403; la base tampoco deja
    que un agente anule"""
    contador, predio_id = fin_02
    comprobante = _comprobante(contador)
    assert _anular(_api('vendedor', 'vendedor-fin03@prueba.local', predio_id), comprobante).status_code == 403
    fijar(Contexto(usuario_id=_fila('select min(id) from nucleo.usuario')[0], predio_id=predio_id,
                   agente_id=_fila("select id from ia.agente where codigo = 'asistente_contable'")[0]))
    with pytest.raises(Exception, match='Un agente de IA no puede anular'), transaction.atomic():
        _fila("update finanzas.comprobante set estado = 'anulado', motivo_anulacion = 'x' where id = %s returning id", comprobante['id'])


def _periodo():
    return _fila("select id from finanzas.periodo_contable where anio = extract(year from current_date) "
                 "and mes = extract(month from current_date)")[0]


def _cerrar(api, periodo):
    return api.post(f'/api/v1/finanzas/periodos-contable/{periodo}/cerrar/')


def test_fin_04_cerrar_periodo_contable_flujo_principal(fin_02):
    """FIN-04 de punta a punta por la API: comprobante contabilizado -> cerrar el mes -> queda cerrado con quién y
    cuándo, se congelan resultados y balance y se publica finanzas.periodo_cerrado"""
    contador, _ = fin_02
    assert _contabilizar(contador, _comprobante(contador)).status_code == 200
    r = _cerrar(contador, _periodo())
    assert (r.status_code, r.data['estado']) == (200, 'cerrado'), r.data
    assert r.data['cerrado_por'] is not None and r.data['cerrado_en']
    assert _fila("select string_agg(tipo || ' ' || coalesce(datos->>'utilidad_neta', datos->>'cuadra'), ', ' order by tipo) "
                 "from finanzas.estado_financiero where desde = date_trunc('month', current_date)") == ('balance_general true, resultados_variable 1170000.00',)
    assert _fila("select count(*) from nucleo.evento_salida where tipo_evento = 'finanzas.periodo_cerrado' and entidad_id = %s", _periodo())[0] == 1


def test_fin_04_hay_borradores(fin_02):
    """1a: hay borradores del mes -> 422 con su número y el periodo sigue abierto"""
    contador, _ = fin_02
    _comprobante(contador)
    r = _cerrar(contador, _periodo())
    assert r.status_code == 422 and 'RC-FIN02' in r.data['detalle'], r.data
    assert contador.get(f'/api/v1/finanzas/periodos-contable/{_periodo()}/').data['estado'] == 'abierto'


def test_fin_04_balance_descuadrado(fin_02):
    """Balance que no cuadra (contrapartida en una cuenta de orden, fuera del balance) -> 422 con la diferencia y no se
    congela nada (decisión del usuario: no se cierra)"""
    contador, _ = fin_02
    _fila("insert into finanzas.cuenta_contable (codigo, nombre, naturaleza, nivel, acepta_movimiento) "
          "values ('8305', 'Prueba cuenta de orden', 'credito', 3, true) returning id")
    assert _contabilizar(contador, _comprobante(contador, contra='8305')).status_code == 200
    r = _cerrar(contador, _periodo())
    assert r.status_code == 422 and 'no cuadra' in r.data['detalle'], r.data
    assert _fila("select count(*) from finanzas.estado_financiero where desde = date_trunc('month', current_date)")[0] == 0


def test_fin_04_cerrado_no_se_reabre(fin_02):
    """Cerrar dos veces -> 400; PATCH a un periodo cerrado -> 422; la base no deja reabrir ni editar lo congelado"""
    contador, _ = fin_02
    periodo = _periodo()
    assert _cerrar(contador, periodo).status_code == 200
    assert _cerrar(contador, periodo).status_code == 400
    r = contador.patch(f'/api/v1/finanzas/periodos-contable/{periodo}/', {'mes': 1}, format='json')
    assert r.status_code == 422 and 'no se reabre' in r.data['detalle'], r.data
    with pytest.raises(Exception, match='no se reabre'), transaction.atomic():
        _fila("update finanzas.periodo_contable set estado = 'abierto' where id = %s returning id", periodo)
    with pytest.raises(Exception, match='es de solo inserci'), transaction.atomic():
        _fila("update finanzas.estado_financiero set datos = '{}' where desde = date_trunc('month', current_date) returning id")


def test_fin_04_cierra_quien_tiene_el_permiso(fin_02):
    """Cerrar exige finanzas.cerrar_periodo (contador o administrador): el vendedor recibe 403; la base tampoco deja que
    un agente cierre"""
    contador, predio_id = fin_02
    assert _cerrar(_api('vendedor', 'vendedor-fin04@prueba.local', predio_id), _periodo()).status_code == 403
    fijar(Contexto(usuario_id=_fila('select min(id) from nucleo.usuario')[0], predio_id=predio_id,
                   agente_id=_fila("select id from ia.agente where codigo = 'asistente_contable'")[0]))
    with pytest.raises(Exception, match='Un agente de IA no puede cerrar'), transaction.atomic():
        _fila("update finanzas.periodo_contable set estado = 'cerrado' where id = %s returning id", _periodo())


@pytest.mark.skip(reason='FIN-05: por construir')
def test_fin_05_clasificar_costos_distribuirlos_actividades_flujo_principal():
    """FIN-05 · Clasificar costos y distribuirlos por actividades"""


@pytest.mark.skip(reason='FIN-06: por construir')
def test_fin_06_elaborar_aprobar_presupuesto_maestro_flujo_principal():
    """FIN-06 · Elaborar y aprobar el presupuesto maestro"""


def _estados(api, ruta, **parametros):
    return api.get(f'/api/v1/finanzas/{ruta}/', parametros)


def test_fin_07_generar_estados_financieros_flujo_principal(fin_02):
    """FIN-07 de punta a punta por la API: venta contabilizada en el centro AVI -> estado de resultados del mes (total y
    por línea) y balance a hoy que cuadra"""
    contador, _ = fin_02
    hoy = _fila('select current_date')[0]
    comprobante = _comprobante(contador)
    avi, adm = (_fila('select id from finanzas.centro_costo where codigo = %s', c)[0] for c in ('AVI', 'ADM'))
    _fila('update finanzas.movimiento_contable set centro_costo_id = %s where comprobante_id = %s returning id', avi, comprobante['id'])
    assert _contabilizar(contador, comprobante).status_code == 200
    r = _estados(contador, 'estado-resultados', desde=hoy.replace(day=1), hasta=hoy)
    assert r.status_code == 200, r.data
    assert (r.data['ingresos_operacionales'], r.data['utilidad_neta']) == (1170000, 1170000)
    assert _estados(contador, 'estado-resultados', desde=hoy.replace(day=1), hasta=hoy, centro=avi).data['ingresos_operacionales'] == 1170000
    assert _estados(contador, 'estado-resultados', desde=hoy.replace(day=1), hasta=hoy, centro=adm).data['ingresos_operacionales'] == 0
    b = _estados(contador, 'balance', hasta=hoy)
    assert (b.status_code, b.data['cuadra'], b.data['activo_total'], b.data['diferencia']) == (200, True, 1170000, 0), b.data


def test_fin_07_balance_descuadrado(fin_02):
    """2a: el balance no cuadra (contrapartida en una cuenta de orden) -> se muestra la diferencia y se avisa al
    contador una sola vez aunque lo abra de nuevo"""
    contador, _ = fin_02
    hoy = _fila('select current_date')[0]
    _fila("insert into finanzas.cuenta_contable (codigo, nombre, naturaleza, nivel, acepta_movimiento) "
          "values ('8305', 'Prueba cuenta de orden', 'credito', 3, true) returning id")
    assert _contabilizar(contador, _comprobante(contador, contra='8305')).status_code == 200
    b = _estados(contador, 'balance', hasta=hoy)
    assert (b.status_code, b.data['cuadra'], b.data['diferencia']) == (200, False, 1170000), b.data
    _estados(contador, 'balance', hasta=hoy)
    assert _fila("select count(*), max(carga->>'diferencia') from nucleo.evento_salida where tipo_evento = 'finanzas.balance_descuadrado' "
                 "and carga->>'hasta' = %s", str(hoy)) == (1, '1170000.00')


def test_fin_07_parametros_invalidos(fin_02):
    """Sin fechas o con desde posterior a hasta -> 400"""
    contador, _ = fin_02
    assert _estados(contador, 'estado-resultados', hasta='2026-12-31').status_code == 400
    assert _estados(contador, 'estado-resultados', desde='2026-12-31', hasta='2026-12-01').status_code == 400
    assert _estados(contador, 'balance').status_code == 400


def test_fin_07_ve_quien_tiene_el_permiso(fin_02):
    """Ver los estados exige finanzas.ver_estados (administrador, contador, familia): la familia los ve, el vendedor
    recibe 403"""
    _, predio_id = fin_02
    familia = _api('familia', 'familia-fin07@prueba.local', predio_id)
    vendedor = _api('vendedor', 'vendedor-fin07@prueba.local', predio_id)
    assert _estados(familia, 'balance', hasta='2026-12-31').status_code == 200
    assert _estados(vendedor, 'balance', hasta='2026-12-31').status_code == 403
    assert _estados(vendedor, 'estado-resultados', desde='2026-12-01', hasta='2026-12-31').status_code == 403


def _indicadores(api, **periodo):
    return api.post('/api/v1/finanzas/indicadores/calcular/', periodo, format='json')


def _meta(codigo, meta):
    """La meta del indicador en el cuadro de mando; fecha_meta lejana para que gane sobre las que ya haya."""
    _fila("delete from estrategia.objetivo where indicador_id = (select id from finanzas.indicador where codigo = %s) returning id", codigo)
    if meta is not None:
        _fila("insert into estrategia.objetivo (perspectiva, descripcion, indicador_id, meta, fecha_meta) "
              "select 'financiera', 'Prueba FIN-08', id, %s, '2999-12-31' from finanzas.indicador where codigo = %s returning id", meta, codigo)


def _semaforos(hasta):
    with connection.cursor() as cur:
        cur.execute("select i.codigo, v.semaforo, v.valor from finanzas.valor_indicador v join finanzas.indicador i on i.id = v.indicador_id "
                    "where v.hasta = %s", [hasta])
        return {codigo: (semaforo, valor) for codigo, semaforo, valor in cur.fetchall()}


def test_fin_08_calcular_indicadores_consultar_tablero_flujo_principal(fin_02):
    """FIN-08 de punta a punta por la API: una venta contabilizada -> calcular el mes -> cada indicador con su semáforo
    contra la meta; los rojos van en finanzas.indicadores_calculados para el Analista de negocio; el tablero se consulta
    con GET valores-indicador/?hasta="""
    contador, _ = fin_02
    hoy = _fila('select current_date')[0]
    assert _contabilizar(contador, _comprobante(contador)).status_code == 200
    _meta('margen_neto', 50)   # margen neto 100 % >= 50 -> verde
    _meta('rsa', 200)          # RSA 100 % < 90 % de 200 -> rojo
    r = _indicadores(contador, desde=str(hoy.replace(day=1)), hasta=str(hoy))
    assert r.status_code == 200 and len(r.data) >= 20, r.data
    tablero = _semaforos(hoy)
    assert tablero['margen_neto'] == ('verde', 100) and tablero['rsa'] == ('rojo', 100), tablero
    assert 'rsa' in _fila("select carga->'rojos' from nucleo.evento_salida where tipo_evento = 'finanzas.indicadores_calculados' "
                          "order by id desc limit 1")[0]
    g = contador.get('/api/v1/finanzas/valores-indicador/', {'hasta': str(hoy), 'tamano': 100})
    assert (g.status_code, g.data['count']) == (200, len(r.data)), g.data


def test_fin_08_indicador_sin_meta(fin_02):
    """2a: indicador con valor pero sin meta -> semáforo 'sin_meta', no verde"""
    contador, _ = fin_02
    hoy = _fila('select current_date')[0]
    assert _contabilizar(contador, _comprobante(contador)).status_code == 200
    _meta('margen_bruto', None)
    assert _indicadores(contador, desde=str(hoy.replace(day=1)), hasta=str(hoy)).status_code == 200
    assert _semaforos(hoy)['margen_bruto'] == ('sin_meta', 100)


def test_fin_08_recalcular_reemplaza(fin_02):
    """Recalcular el mismo periodo reemplaza sus valores (decisión del usuario): uno por indicador, con la meta nueva"""
    contador, _ = fin_02
    hoy = _fila('select current_date')[0]
    periodo = {'desde': str(hoy.replace(day=1)), 'hasta': str(hoy)}
    assert _contabilizar(contador, _comprobante(contador)).status_code == 200
    _meta('margen_neto', 200)
    n = len(_indicadores(contador, **periodo).data)
    _meta('margen_neto', 50)
    assert len(_indicadores(contador, **periodo).data) == n
    assert _fila("select count(*) from finanzas.valor_indicador where desde = %s and hasta = %s", periodo['desde'], hoy)[0] == n
    assert _semaforos(hoy)['margen_neto'][0] == 'verde'


def test_fin_08_parametros_invalidos(fin_02):
    """Sin fechas, desde posterior a hasta o una fecha mal escrita en el tablero -> 400"""
    contador, _ = fin_02
    assert _indicadores(contador, hasta='2026-12-31').status_code == 400
    assert _indicadores(contador, desde='2026-12-31', hasta='2026-12-01').status_code == 400
    assert contador.get('/api/v1/finanzas/valores-indicador/', {'hasta': 'ayer'}).status_code == 400


def test_fin_08_calcula_quien_tiene_el_permiso(fin_02):
    """Calcular exige finanzas.calcular_indicadores (administrador, contador, familia): la familia calcula, el vendedor
    recibe 403"""
    _, predio_id = fin_02
    familia = _api('familia', 'familia-fin08@prueba.local', predio_id)
    vendedor = _api('vendedor', 'vendedor-fin08@prueba.local', predio_id)
    assert _indicadores(familia, desde='2026-12-01', hasta='2026-12-31').status_code == 200
    assert _indicadores(vendedor, desde='2026-12-01', hasta='2026-12-31').status_code == 403


@pytest.mark.skip(reason='FIN-09: por construir')
def test_fin_09_analizar_estados_vertical_horizontal_fuentes_flujo_principal():
    """FIN-09 · Analizar estados: vertical, horizontal, fuentes y usos"""


@pytest.mark.skip(reason='FIN-10: por construir')
def test_fin_10_calcular_punto_equilibrio_palancas_flujo_principal():
    """FIN-10 · Calcular punto de equilibrio y palancas"""


@pytest.mark.skip(reason='FIN-11: por construir')
def test_fin_11_gestionar_anticipos_proveedores_flujo_principal():
    """FIN-11 · Gestionar anticipos a proveedores"""


@pytest.mark.skip(reason='FIN-12: por construir')
def test_fin_12_emitir_informe_indicadores_para_credito_flujo_principal():
    """FIN-12 · Emitir un informe de indicadores para crédito"""


CUENTAS = '/api/v1/finanzas/cuentas-contable/'


def test_fin_01_configurar_plan_cuentas_centros_costo_flujo_principal(fin_02):
    """FIN-01 de punta a punta: el contador agrega la subcuenta 110505 «Caja general» bajo Caja (la base la pone un nivel
    más abajo) y el centro de costo de apicultura. La subcuenta recibe movimientos; desactivada (1a) ya no recibe nuevos,
    conserva los que tiene y no se puede borrar."""
    contador, _ = fin_02
    caja = _fila("select id, nivel from finanzas.cuenta_contable where codigo = '1105'")
    r = contador.post(CUENTAS, {'codigo': '110505', 'nombre': 'Caja general', 'naturaleza': 'debito', 'nivel': 1, 'padre': caja[0],
                                'acepta_movimiento': True}, format='json')
    assert r.status_code == 201 and r.data['nivel'] == caja[1] + 1 and r.data['activa'] is True, r.data
    subcuenta = r.data['id']
    r = contador.post('/api/v1/finanzas/centros-costo/', {'codigo': 'API', 'nombre': 'Apicultura'}, format='json')
    assert r.status_code == 201, r.data
    comprobante = contador.post('/api/v1/finanzas/comprobantes/', {'tipo': 'ingreso', 'numero': 'RC-FIN01', 'descripcion': 'Prueba',
                                                                   'fecha': str(_fila('select current_date')[0])}, format='json').data['id']
    movimientos = f'/api/v1/finanzas/comprobantes/{comprobante}/movimientos/'
    assert contador.post(movimientos, {'cuenta': subcuenta, 'debito': 1000, 'credito': 0}, format='json').status_code == 201
    assert contador.patch(f'{CUENTAS}{subcuenta}/', {'activa': False}, format='json').status_code == 200
    r = contador.post(movimientos, {'cuenta': subcuenta, 'debito': 500, 'credito': 0}, format='json')
    assert r.status_code == 422 and 'no recibe movimientos' in str(r.data), r.data
    assert _fila('select count(*) from finanzas.movimiento_contable where cuenta_id = %s', subcuenta)[0] == 1
    with pytest.raises(IntegrityError), transaction.atomic():
        _fila('delete from finanzas.cuenta_contable where id = %s', subcuenta)


def test_fin_01_reglas_del_plan_422(fin_02):
    """La subcuenta que no empieza con el código de su cuenta superior y la cuenta que no es auxiliar no reciben líneas."""
    contador, _ = fin_02
    caja = _fila("select id from finanzas.cuenta_contable where codigo = '1105'")[0]
    r = contador.post(CUENTAS, {'codigo': '220599', 'nombre': 'Mal ubicada', 'naturaleza': 'debito', 'nivel': 4, 'padre': caja},
                      format='json')
    assert r.status_code == 422 and 'debe empezar' in str(r.data), r.data
    titulo = contador.post(CUENTAS, {'codigo': '110510', 'nombre': 'Cajas menores', 'naturaleza': 'debito', 'nivel': 4, 'padre': caja},
                           format='json').data['id']
    comprobante = contador.post('/api/v1/finanzas/comprobantes/', {'tipo': 'ingreso', 'numero': 'RC-FIN01B', 'descripcion': 'Prueba',
                                                                   'fecha': str(_fila('select current_date')[0])}, format='json').data['id']
    r = contador.post(f'/api/v1/finanzas/comprobantes/{comprobante}/movimientos/', {'cuenta': titulo, 'debito': 1, 'credito': 0},
                      format='json')
    assert r.status_code == 422 and 'no es auxiliar' in str(r.data), r.data


def test_fin_01_sin_permiso_403(fin_02):
    """El vendedor ve el plan de cuentas pero no lo cambia ni crea centros de costo (403)."""
    _, predio = fin_02
    vendedor = _api('vendedor', 'vendedor-fin01@prueba.local', predio)
    assert vendedor.get(CUENTAS).status_code == 200
    assert vendedor.post(CUENTAS, {'codigo': '9', 'nombre': 'X', 'naturaleza': 'debito', 'nivel': 1}, format='json').status_code == 403
    assert vendedor.post('/api/v1/finanzas/centros-costo/', {'codigo': 'X', 'nombre': 'X'}, format='json').status_code == 403
