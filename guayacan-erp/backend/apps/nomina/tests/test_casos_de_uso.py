"""Pruebas de aceptación de los casos de uso de nomina.

Cada función es la prueba del flujo principal de un caso de uso. Están marcadas con @pytest.mark.skip
(«saltar») porque el caso aún no está construido. Al construirlo:
1. Quite la línea @pytest.mark.skip.
2. Escriba la prueba del flujo principal y agregue una por cada flujo alterno de la especificación.
3. Corra pytest desde la carpeta backend (necesita la base cargada; ver INSTALAR.md)."""
import csv
import io

import openpyxl
import pytest
from django.contrib.auth import get_user_model
from django.db import connection, transaction
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from guayacan.autenticacion import emitir_tokens


def _fila(sql, *params):
    with connection.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchone()


def _api(rol, correo, predio):
    """Cliente de API de una persona nueva con ese rol en la finca."""
    usuario = _fila("insert into nucleo.usuario (nombre_completo, correo, contrasena_hash) values ('Prueba NOM', %s, 'x') "
                    "returning id", correo)[0]
    _fila("insert into nucleo.usuario_rol (usuario_id, rol_id) select %s, id from nucleo.rol where codigo = %s returning id", usuario, rol)
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {emitir_tokens(get_user_model().objects.get(pk=usuario), predio)['acceso']}")
    return c


@pytest.fixture
def nom(en_finca):
    """Personas con la API (administrador, contador, familia, encargado, vendedor), dos trabajadores de contrato que
    entraron antes del periodo (1.500.000 y 4.000.000) y el periodo de noviembre de 2026 abierto. Devuelve un diccionario."""
    usuario_id, predio_id = _fila('select u.id, f.predio_id from nucleo.usuario u cross join lateral nucleo.predios_del_usuario(u.id) f '
                                  'order by 2, 1 limit 1')
    en_finca(predio=predio_id, usuario=usuario_id)
    api = {rol: _api(rol, f'{rol}-nom@prueba.local', predio_id)
           for rol in ('administrador', 'contador', 'familia', 'encargado_finca', 'vendedor')}
    empleados = []
    for nombre, salario in (('Operaria NOM', 1500000), ('Mayordomo NOM', 4000000)):
        tercero = _fila("insert into terceros.tercero (tipo_persona, nombres) values ('natural', %s) returning id", nombre)[0]
        empleados.append(_fila("insert into terceros.empleado (tercero_id, cargo, tipo_vinculacion, salario_base, fecha_ingreso) "
                               "values (%s, 'operario', 'termino_indefinido', %s, '2026-01-01') returning id", tercero, salario)[0])
    r = api['contador'].post('/api/v1/nomina/periodos-nomina/', {'codigo': 'PRB-2026-11', 'tipo': 'mensual', 'desde': '2026-11-01',
                             'hasta': '2026-11-30'}, format='json')
    assert r.status_code == 201, r.data
    return {**api, 'empleados': empleados, 'periodo': r.data['id']}


def _concepto(codigo):
    return _fila('select id from nomina.concepto_nomina where codigo = %s', codigo)[0]


def test_nom_01_configurar_conceptos_tarifas_nomina_flujo_principal(nom):
    """NOM-01: el contador revisa los conceptos iniciales, cambia el nombre de uno y crea uno nuevo (bonificación)."""
    contador = nom['contador']
    codigos = {c['codigo'] for c in contador.get('/api/v1/nomina/conceptos-nomina/', {'tamano': 100}).data['results']}
    assert {'SALARIO', 'AUX_TRANSPORTE', 'JORNAL', 'DESTAJO', 'HED', 'RN', 'SALUD_EMP', 'PENSION_EMP', 'PRESTAMO'} <= codigos
    r = contador.patch(f"/api/v1/nomina/conceptos-nomina/{_concepto('PRESTAMO')}/", {'nombre': 'Préstamo autorizado'}, format='json')
    assert r.status_code == 200, r.data
    r = contador.post('/api/v1/nomina/conceptos-nomina/', {'codigo': 'BONO_PRB', 'nombre': 'Bonificación', 'tipo': 'devengado',
                      'base': 'valor_fijo'}, format='json')
    assert r.status_code == 201, r.data


def test_nom_01_alternos_y_permisos(nom):
    """Un concepto que usan las reglas no se desactiva ni cambia de código: 422; uno con novedades no cambia de tipo: 422.
    Solo administrador y contador escriben conceptos: 403."""
    contador = nom['contador']
    url = f"/api/v1/nomina/conceptos-nomina/{_concepto('SALARIO')}/"
    assert contador.patch(url, {'activo': False}, format='json').status_code == 422
    assert contador.patch(url, {'codigo': 'SUELDO'}, format='json').status_code == 422
    prestamo = _concepto('PRESTAMO')
    _fila("insert into nomina.novedad (periodo_id, empleado_id, concepto_id, valor, origen) values (%s, %s, %s, 50000, 'manual') returning id",
          nom['periodo'], nom['empleados'][0], prestamo)
    assert contador.patch(f'/api/v1/nomina/conceptos-nomina/{prestamo}/', {'tipo': 'devengado'}, format='json').status_code == 422
    assert nom['encargado_finca'].post('/api/v1/nomina/conceptos-nomina/', {'codigo': 'X', 'nombre': 'X', 'tipo': 'devengado',
                                       'base': 'valor_fijo'}, format='json').status_code == 403


def _novedades(nom, empleado):
    return sorted(_fila("select coalesce(array_agg(c.codigo || ':' || n.cantidad::int || ':' || n.valor::bigint order by c.codigo), '{}') "
                        'from nomina.novedad n join nomina.concepto_nomina c on c.id = n.concepto_id where n.periodo_id = %s and n.empleado_id = %s',
                        nom['periodo'], empleado)[0])


def test_nom_02_preparar_prenomina_flujo_principal(nom):
    """NOM-02 de punta a punta: el contador prepara la prenómina -> 30 días de salario a cada contrato y auxilio de
    transporte solo a quien gana hasta 2 SMMLV; el periodo queda en prenómina con quién la preparó. Correrla otra vez no
    repite nada. 2b: quien entró a mitad de mes gana proporcional (15 días)."""
    operaria, mayordomo = nom['empleados']
    tercero = _fila("insert into terceros.tercero (tipo_persona, nombres) values ('natural', 'Nueva NOM') returning id")[0]
    nueva = _fila("insert into terceros.empleado (tercero_id, cargo, tipo_vinculacion, salario_base, fecha_ingreso) "
                  "values (%s, 'operario', 'termino_fijo', 1500000, '2026-11-16') returning id", tercero)[0]
    r = nom['contador'].post(f"/api/v1/nomina/periodos/{nom['periodo']}/prenomina/")
    assert (r.status_code, r.data['estado'], r.data['preparado_por'] is not None) == (200, 'prenomina', True), r.data
    aux = int(_fila("select round(nucleo.parametro_valor('auxilio_transporte', '2026-11-30') / 30 * 30, 0)")[0])
    assert _novedades(nom, operaria) == [f'AUX_TRANSPORTE:30:{aux}', 'SALARIO:30:1500000']
    assert _novedades(nom, mayordomo) == ['SALARIO:30:4000000']
    assert 'SALARIO:15:750000' in _novedades(nom, nueva)
    assert nom['contador'].post(f"/api/v1/nomina/periodos/{nom['periodo']}/prenomina/").data['novedades_nuevas'] == 0


def test_nom_02_alternos_y_permisos(nom):
    """Un periodo anulado no prepara prenómina: 422. Abrir periodos y preparar exigen nomina.preparar (contador,
    encargado): el vendedor no (403)."""
    assert nom['vendedor'].post(f"/api/v1/nomina/periodos/{nom['periodo']}/prenomina/").status_code == 403
    assert nom['vendedor'].post('/api/v1/nomina/periodos-nomina/', {'codigo': 'X', 'tipo': 'mensual', 'desde': '2026-12-01',
                                'hasta': '2026-12-31'}, format='json').status_code == 403
    _fila("update nomina.periodo_nomina set estado = 'anulado' where id = %s returning id", nom['periodo'])
    assert nom['encargado_finca'].post(f"/api/v1/nomina/periodos/{nom['periodo']}/prenomina/").status_code == 422


def _novedad(cliente, nom, codigo, **datos):
    return cliente.post('/api/v1/nomina/novedades/', {'periodo': nom['periodo'], 'empleado': nom['empleados'][0],
                        'concepto': _concepto(codigo), **datos}, format='json')


def test_nom_03_registrar_novedades_manuales_flujo_principal(nom):
    """NOM-03 de punta a punta: el contador registra 4 horas extra a $10.000 (la base calcula $40.000) y un descuento de
    préstamo por $50.000; quedan como manuales aunque se pida otro origen; se corrigen mientras el periodo está abierto."""
    r = _novedad(nom['contador'], nom, 'HED', cantidad='4', valor_unitario='10000', origen='tarea')
    assert (r.status_code, r.data['valor'], r.data['origen']) == (201, '40000.00', 'manual'), r.data
    r = _novedad(nom['contador'], nom, 'PRESTAMO', valor='50000', observacion='Cuota 1 de 4')
    assert r.status_code == 201, r.data
    assert nom['contador'].patch(f"/api/v1/nomina/novedades/{r.data['id']}/", {'valor': '45000'}, format='json').status_code == 200


def test_nom_03_alternos_y_permisos(nom):
    """3a periodo cerrado o anulado: no recibe novedades ni se corrigen (422). El vendedor no registra novedades (403)."""
    assert _novedad(nom['vendedor'], nom, 'HED', cantidad='1', valor_unitario='1').status_code == 403
    novedad = _novedad(nom['contador'], nom, 'HED', cantidad='1', valor_unitario='1').data['id']
    _fila("update nomina.periodo_nomina set estado = 'anulado' where id = %s returning id", nom['periodo'])
    assert _novedad(nom['contador'], nom, 'HED', cantidad='1', valor_unitario='1').status_code == 422
    assert nom['contador'].patch(f'/api/v1/nomina/novedades/{novedad}/', {'valor': '2'}, format='json').status_code == 422


@pytest.fixture
def nom_04(nom):
    """El periodo con su prenómina preparada. Devuelve nom."""
    assert nom['contador'].post(f"/api/v1/nomina/periodos/{nom['periodo']}/prenomina/").status_code == 200
    return nom


def _liquidar(nom):
    return nom['contador'].post(f"/api/v1/nomina/periodos/{nom['periodo']}/liquidar/")


def test_nom_04_liquidar_nomina_flujo_principal(nom_04):
    """NOM-04 de punta a punta: el contador liquida -> la operaria (1.500.000 + auxilio) aporta 4 % a salud y 4 % a
    pensión sobre el salario y su neto es devengado menos 120.000; tiene provisiones de prestaciones; la causación queda
    en borrador, cuadrada, con el gasto 5105 contra 2370, 2505 y 2510. 1a: liquidar otra vez reemplaza todo."""
    nom = nom_04
    r = _liquidar(nom)
    assert r.status_code == 200 and r.data['comprobante'], r.data
    operaria = nom['empleados'][0]
    dev, ded, neto = _fila('select total_devengado, total_deducciones, neto from nomina.liquidacion where periodo_id = %s and empleado_id = %s',
                           nom['periodo'], operaria)
    assert (ded, neto) == (120000, dev - 120000) and dev > 1500000
    assert _fila('select count(*) from nomina.provision_prestacion where periodo_id = %s and empleado_id = %s', nom['periodo'], operaria)[0] == 4
    debitos, creditos, cuentas = _fila("select sum(m.debito), sum(m.credito), string_agg(distinct c.codigo, ',') from finanzas.movimiento_contable m "
                                       'join finanzas.cuenta_contable c on c.id = m.cuenta_id where m.comprobante_id = %s', r.data['comprobante'])
    assert debitos == creditos and cuentas == '2370,2505,2510,5105'
    otra = _liquidar(nom).data['comprobante']
    assert otra != r.data['comprobante'] and _fila('select count(*) from finanzas.comprobante where id = %s', r.data['comprobante'])[0] == 0
    liquidacion = _fila('select id from nomina.liquidacion where periodo_id = %s and empleado_id = %s', nom['periodo'], operaria)[0]
    assert nom['vendedor'].get(f'/api/v1/nomina/liquidaciones/{liquidacion}/detalles/').status_code == 200


def test_nom_04_alternos_y_permisos(nom):
    """Liquidar sin prenómina: 422; con la causación ya contabilizada: 422 (primero se anula). El encargado no liquida (403)."""
    assert _liquidar(nom).status_code == 422
    assert nom['contador'].post(f"/api/v1/nomina/periodos/{nom['periodo']}/prenomina/").status_code == 200
    assert nom['encargado_finca'].post(f"/api/v1/nomina/periodos/{nom['periodo']}/liquidar/").status_code == 403
    comprobante = _liquidar(nom).data['comprobante']
    assert nom['contador'].post(f'/api/v1/finanzas/comprobantes/{comprobante}/contabilizar/').status_code == 200
    r = _liquidar(nom)
    assert r.status_code == 422 and 'contabilizada' in str(r.data), r.data


def _causacion(nom):
    """Liquida el periodo y deja su causación en borrador. Devuelve el id del comprobante."""
    return _liquidar(nom).data['comprobante']


def test_nom_05_cerrar_periodo_nomina_flujo_principal(nom_04):
    """NOM-05 de punta a punta: el contador contabiliza la causación y la familia cierra -> cierra la familia, aprueba el
    contador, las liquidaciones quedan aprobadas y el periodo ya no se edita ni se cierra otra vez (422)."""
    nom = nom_04
    comprobante = _causacion(nom)
    assert nom['contador'].post(f'/api/v1/finanzas/comprobantes/{comprobante}/contabilizar/').status_code == 200
    r = nom['familia'].post(f"/api/v1/nomina/periodos/{nom['periodo']}/cerrar/")
    assert r.status_code == 200 and r.data['estado'] == 'cerrado', r.data
    contabilizo = _fila('select aprobado_por from finanzas.comprobante where id = %s', comprobante)[0]
    assert r.data['aprobado_por'] == contabilizo, f"aprueba quien contabilizó ({contabilizo}), no {r.data['aprobado_por']}"
    assert r.data['cerrado_por'] is not None, 'el cierre registra quién cerró'
    assert r.data['cerrado_por'] != r.data['aprobado_por'], 'cierran y aprueban dos personas distintas'
    assert _fila("select bool_and(estado = 'aprobada') from nomina.liquidacion where periodo_id = %s", nom['periodo'])[0]
    assert nom['familia'].post(f"/api/v1/nomina/periodos/{nom['periodo']}/cerrar/").status_code == 422
    assert nom['contador'].patch(f"/api/v1/nomina/periodos-nomina/{nom['periodo']}/", {'codigo': 'OTRO'}, format='json').status_code == 422


def _agente_api(correo, predio, agente):
    """Cliente de API con el token de un agente que actúa por esa persona (claim agente_id, como lo lee guayacan/contexto.py)."""
    acceso = RefreshToken.for_user(get_user_model().objects.get(correo=correo)).access_token
    acceso['predio_id'], acceso['su'], acceso['agente_id'] = predio, False, agente
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f'Bearer {acceso}')
    return c


def test_nom_05_alternos_y_permisos(nom_04, en_finca):
    """2b sin causación contabilizada: 422. 2a quien contabilizó no cierra también: 422. Encargado y vendedor: 403.
    2c un agente no cierra: 403 en la API (SoloPersonas) y la base lo rechaza igual (exigir_persona)."""
    nom = nom_04
    cerrar = f"/api/v1/nomina/periodos/{nom['periodo']}/cerrar/"
    comprobante = _causacion(nom)
    r = nom['familia'].post(cerrar)
    assert r.status_code == 422 and 'contabilizada' in str(r.data), r.data
    assert nom['encargado_finca'].post(cerrar).status_code == 403 and nom['vendedor'].post(cerrar).status_code == 403
    assert nom['contador'].post(f'/api/v1/finanzas/comprobantes/{comprobante}/contabilizar/').status_code == 200
    r = nom['contador'].post(cerrar)
    assert r.status_code == 422 and 'no puede ser quien contabiliz' in str(r.data), r.data

    familia, predio = _fila("select u.id, p.predio_id from nucleo.usuario u, nomina.periodo_nomina p "
                            "where u.correo = 'familia-nom@prueba.local' and p.id = %s", nom['periodo'])
    agente = _fila("select id from ia.agente where codigo = 'asistente_contable'")[0]
    r = _agente_api('familia-nom@prueba.local', predio, agente).post(cerrar)
    assert r.status_code == 403 and 'agente de IA' in str(r.data), r.data
    en_finca(predio=predio, usuario=familia, agente=agente)
    with pytest.raises(Exception, match='Un agente de IA no puede cerrar la n'), transaction.atomic():
        _fila('select nomina.cerrar(%s)', nom['periodo'])
    assert _fila('select estado from nomina.periodo_nomina where id = %s', nom['periodo'])[0] == 'prenomina'


@pytest.fixture
def nom_06(nom_04):
    """El periodo liquidado, con la causación contabilizada por el contador y cerrado por la familia. Devuelve nom con
    'liquidaciones' (operaria, mayordomo) como (id, neto)."""
    nom = nom_04
    comprobante = _causacion(nom)
    assert nom['contador'].post(f'/api/v1/finanzas/comprobantes/{comprobante}/contabilizar/').status_code == 200
    assert nom['familia'].post(f"/api/v1/nomina/periodos/{nom['periodo']}/cerrar/").status_code == 200
    return {**nom, 'liquidaciones': [_fila('select id, neto from nomina.liquidacion where periodo_id = %s and empleado_id = %s', nom['periodo'], e)
                                     for e in nom['empleados']]}


def _preparar(api, liquidacion, valor):
    return api.post('/api/v1/nomina/pagos-nomina/', {'liquidacion': liquidacion, 'medio': 'transferencia', 'valor': str(valor)}, format='json')


def test_nom_06_preparar_aprobar_pagos_nomina_flujo_principal(nom_06):
    """NOM-06 de punta a punta con un pago grande (mayordomo, neto sobre monto_doble_aprobacion de 3.000.000): el contador
    prepara, la familia aprueba, 4a pagar sin segunda aprobación: 422; el encargado da la segunda y el contador registra la
    referencia -> la liquidación queda pagada y el pago hecho ya no se edita."""
    nom = nom_06
    liquidacion, neto = nom['liquidaciones'][1]
    assert neto > 3000000
    r = _preparar(nom['contador'], liquidacion, neto)
    assert r.status_code == 201 and r.data['preparado_por'] is not None, r.data
    pago = f"/api/v1/nomina/pagos-nomina/{r.data['id']}/"
    r = nom['familia'].post(pago + 'aprobar/')
    assert r.status_code == 200 and r.data['aprobado_por'] not in (None, r.data['preparado_por']), r.data
    r = nom['contador'].post(pago + 'pagar/', {'referencia': 'TRF-001'}, format='json')
    assert r.status_code == 422 and 'segunda aprobaci' in str(r.data), r.data
    r = nom['encargado_finca'].post(pago + 'segunda-aprobacion/')
    assert r.status_code == 200 and r.data['segunda_aprobacion_por'] is not None, r.data
    r = nom['contador'].post(pago + 'pagar/', {'referencia': 'TRF-001'}, format='json')
    assert r.status_code == 200 and r.data['referencia'] == 'TRF-001' and r.data['pagado_en'], r.data
    assert _fila('select estado from nomina.liquidacion where id = %s', liquidacion)[0] == 'pagada'
    assert nom['contador'].patch(pago, {'medio': 'efectivo'}, format='json').status_code == 422


def test_nom_06_segregacion_de_firmas(nom_06):
    """Cada firma con su permiso: el encargado (segunda aprobación) no da la primera (403); el contador (prepara) no
    aprueba; ni la familia ni el administrador preparan ni pagan. La segunda no va antes de la primera; el pago aprobado no
    cambia; sin referencia: 400. Un agente no aprueba (403)."""
    nom = nom_06
    liquidacion, neto = nom['liquidaciones'][0]
    for rol in ('familia', 'administrador', 'encargado_finca'):
        assert _preparar(nom[rol], liquidacion, neto).status_code == 403, rol
    r = _preparar(nom['contador'], liquidacion, neto)
    assert r.status_code == 201, r.data
    pago = f"/api/v1/nomina/pagos-nomina/{r.data['id']}/"
    assert nom['encargado_finca'].post(pago + 'aprobar/').status_code == 403
    assert nom['contador'].post(pago + 'aprobar/').status_code == 403
    r = nom['encargado_finca'].post(pago + 'segunda-aprobacion/')
    assert r.status_code == 422 and 'despu' in str(r.data), r.data
    predio = _fila('select predio_id from nomina.periodo_nomina where id = %s', nom['periodo'])[0]
    agente = _fila("select id from ia.agente where codigo = 'asistente_contable'")[0]
    assert _agente_api('familia-nom@prueba.local', predio, agente).post(pago + 'aprobar/').status_code == 403
    assert nom['familia'].post(pago + 'aprobar/').status_code == 200
    r = nom['contador'].patch(pago, {'valor': '1000'}, format='json')
    assert r.status_code == 422 and 'aprobado' in str(r.data), r.data
    assert nom['contador'].post(pago + 'pagar/', {}, format='json').status_code == 400
    for rol in ('familia', 'administrador'):
        assert nom[rol].post(pago + 'pagar/', {'referencia': 'X'}, format='json').status_code == 403, rol
    r = nom['contador'].post(pago + 'pagar/', {'referencia': 'BREB-77'}, format='json')
    assert r.status_code == 200 and r.data['referencia'] == 'BREB-77', r.data


def test_nom_06_valor_y_liquidacion(nom_06):
    """1a el pago no supera el neto (422). Una liquidación sin aprobar (periodo sin cerrar) no se paga (422)."""
    nom = nom_06
    liquidacion, neto = nom['liquidaciones'][0]
    r = _preparar(nom['contador'], liquidacion, neto + 1)
    assert r.status_code == 422 and 'supera el neto' in str(r.data), r.data
    _fila("update nomina.liquidacion set estado = 'borrador' where id = %s returning id", liquidacion)  # como antes del cierre
    r = _preparar(nom['contador'], liquidacion, 1)
    assert r.status_code == 422 and 'aprobadas' in str(r.data), r.data


def test_nom_06_2a_quien_prepara_no_aprueba(nom_06):
    """2a de punta a punta: hoy ningún rol tiene preparar_pago y aprobar_pago, así que la prueba arma una persona con los
    roles contador y familia; prepara el pago y al aprobarlo recibe 422 «dos personas». El pago sigue sin aprobar."""
    nom = nom_06
    predio = _fila('select predio_id from nomina.periodo_nomina where id = %s', nom['periodo'])[0]
    doble = _api('contador', 'doble-nom@prueba.local', predio)
    _fila("insert into nucleo.usuario_rol (usuario_id, rol_id) select u.id, r.id from nucleo.usuario u, nucleo.rol r "
          "where u.correo = 'doble-nom@prueba.local' and r.codigo = 'familia' returning id")
    liquidacion, neto = nom['liquidaciones'][0]
    r = _preparar(doble, liquidacion, neto)
    assert r.status_code == 201, r.data
    r = doble.post(f"/api/v1/nomina/pagos-nomina/{r.data['id']}/aprobar/")
    assert r.status_code == 422 and 'dos personas' in str(r.data), r.data
    assert _fila('select aprobado_por from nomina.pago_nomina where preparado_por = (select id from nucleo.usuario '
                 "where correo = 'doble-nom@prueba.local')")[0] is None


@pytest.fixture
def pago_aprobado(nom_06):
    """Pago del mayordomo (sobre el umbral) preparado por el contador y aprobado por la familia. Devuelve (nom, ruta)."""
    nom = nom_06
    liquidacion, neto = nom['liquidaciones'][1]
    r = _preparar(nom['contador'], liquidacion, neto)
    assert r.status_code == 201, r.data
    ruta = f"/api/v1/nomina/pagos-nomina/{r.data['id']}/"
    assert nom['familia'].post(ruta + 'aprobar/').status_code == 200
    return nom, ruta


@pytest.mark.parametrize('rol, accion, cuerpo', [
    ('contador', 'preparar', None), ('familia', 'aprobar/', None),
    ('encargado_finca', 'segunda-aprobacion/', None), ('contador', 'pagar/', {'referencia': 'AGENTE-1'})])
def test_nom_06_agente_recibe_403(pago_aprobado, rol, accion, cuerpo):
    """2c en cada endpoint: un agente que actúa por la persona con el permiso recibe 403 (SoloPersonas) y nada cambia."""
    nom, ruta = pago_aprobado
    predio = _fila('select predio_id from nomina.periodo_nomina where id = %s', nom['periodo'])[0]
    agente = _agente_api(f'{rol}-nom@prueba.local', predio, _fila("select id from ia.agente where codigo = 'asistente_contable'")[0])
    antes = _fila('select count(*), max(segunda_aprobacion_por), max(pagado_en) from nomina.pago_nomina')
    if accion == 'preparar':
        r = _preparar(agente, nom['liquidaciones'][0][0], 1)
    else:
        r = agente.post(ruta + accion, cuerpo, format='json')
    assert r.status_code == 403 and 'agente de IA' in str(r.data), r.data
    assert _fila('select count(*), max(segunda_aprobacion_por), max(pagado_en) from nomina.pago_nomina') == antes


def test_nom_06_repetir_cada_post(pago_aprobado):
    """Cada POST repetido da 422 y no cambia nada: aprobar otra vez (la misma familia o el administrador, que no
    sobrescribe), la segunda aprobación otra vez y pagar otra vez con la misma referencia (no es idempotente: el pago
    hecho no se edita). Preparar «otra vez» crea otro pago y no pasa del neto: 422; preparado_por no se envía."""
    nom, ruta = pago_aprobado
    pago_id = int(ruta.rstrip('/').rsplit('/', 1)[1])
    firmas = lambda: _fila('select preparado_por, aprobado_por, segunda_aprobacion_por, pagado_en, referencia '  # noqa: E731
                           'from nomina.pago_nomina where id = %s', pago_id)
    antes = firmas()
    for api in (nom['familia'], nom['administrador']):
        r = api.post(ruta + 'aprobar/')
        assert r.status_code == 422 and 'ya tiene la primera' in str(r.data), r.data
    assert firmas() == antes
    liquidacion, neto = nom['liquidaciones'][1]
    r = _preparar(nom['contador'], liquidacion, neto)
    assert r.status_code == 422 and 'supera el neto' in str(r.data), r.data
    assert nom['contador'].patch(ruta, {'preparado_por': antes[1]}, format='json').data['preparado_por'] == antes[0]
    assert nom['encargado_finca'].post(ruta + 'segunda-aprobacion/').status_code == 200
    segunda = firmas()
    r = nom['encargado_finca'].post(ruta + 'segunda-aprobacion/')
    assert r.status_code == 422 and 'ya tiene la segunda' in str(r.data), r.data
    assert firmas() == segunda
    assert nom['contador'].post(ruta + 'pagar/', {'referencia': 'TRF-9'}, format='json').status_code == 200
    pagado = firmas()
    r = nom['contador'].post(ruta + 'pagar/', {'referencia': 'TRF-9'}, format='json')
    assert r.status_code == 422 and 'ya se hizo' in str(r.data), r.data
    assert firmas() == pagado


def _csv(respuesta):
    """Filas del CSV descargado (UTF-8 con BOM y «;»), como diccionarios por encabezado."""
    texto = respuesta.content.decode('utf-8')
    assert texto.startswith('﻿'), 'el CSV lleva BOM para que Excel lea las tildes'
    return list(csv.DictReader(io.StringIO(texto.lstrip('﻿')), delimiter=';'))


def test_nom_07_generar_pila_exportar_contador_flujo_principal(nom_06):
    """NOM-07 de punta a punta con el periodo cerrado: el contador descarga la PILA (resumen de aportes; la operaria con IBC
    de 1.500.000 aporta 8 % y el empleador 8,5 + 12 + 0,522 + 4 + 2 + 3 %) y exporta en CSV y en Excel; cada descarga queda
    registrada con quién la hizo."""
    nom = nom_06
    base = f"/api/v1/nomina/periodos/{nom['periodo']}/"
    r = nom['contador'].get(base + 'pila/')
    assert r.status_code == 200 and r['Content-Type'].startswith('text/csv'), r.content[:200]
    assert r['Content-Disposition'] == 'attachment; filename="PILA_PRB-2026-11.csv"'
    filas = {f['trabajador']: f for f in _csv(r)}
    operaria = filas['Operaria NOM']
    assert (operaria['dias'], operaria['ibc'], operaria['salud_trabajador'], operaria['pension_trabajador']) == ('30,00', '1500000,00', '60000,00', '60000,00')
    assert (operaria['salud_empleador'], operaria['pension_empleador'], operaria['arl'], operaria['caja'], operaria['sena'], operaria['icbf']) == \
        ('127500', '180000', '7830', '60000', '30000', '45000')
    assert operaria['total'] == '570330,00' and len(filas) == 2
    assert _fila('select count(*) from nomina.planilla_pila where periodo_id = %s', nom['periodo'])[0] == 1

    r = nom['contador'].get(base + 'exportar/', {'formato': 'csv'})
    assert r.status_code == 200 and r['Content-Disposition'] == 'attachment; filename="nomina_PRB-2026-11.csv"'
    lineas = _csv(r)
    assert {'SALARIO', 'AUX_TRANSPORTE', 'SALUD_EMP', 'PENSION_EMP'} <= {f['concepto'] for f in lineas if f['trabajador'] == 'Operaria NOM'}
    r = nom['contador'].get(base + 'exportar/', {'formato': 'excel'})
    assert r.status_code == 200 and r['Content-Disposition'] == 'attachment; filename="nomina_PRB-2026-11.xlsx"'
    hoja = openpyxl.load_workbook(io.BytesIO(r.content)).active
    assert [c.value for c in hoja[1]][:4] == ['tipo_documento', 'numero_documento', 'trabajador', 'concepto'] and hoja.max_row == len(lineas) + 1
    assert _fila("select string_agg(formato, ',' order by id), bool_and(generado_por is not null) from nomina.exportacion_nomina "
                 'where periodo_id = %s', nom['periodo']) == ('csv,excel', True)
    # SEG-03 2b: cada descarga queda en la auditoría como exportación (la vigila seguridad.vigilar_exportaciones())
    assert _fila("select count(*) from nucleo.auditoria where accion = 'exportar' and esquema_tabla = 'nomina.periodo_nomina' "
                 'and registro_id = %s', nom['periodo'])[0] == 3


def test_nom_07_alternos_y_permisos(nom_04):
    """Periodo sin cerrar: 422 en la PILA y en la exportación. Formatos sin plantilla (siigo...) o desconocidos: 400. Solo el
    contador descarga: familia, administrador y encargado reciben 403. Nada queda registrado."""
    nom = nom_04
    base = f"/api/v1/nomina/periodos/{nom['periodo']}/"
    for ruta in ('pila/', 'exportar/?formato=csv'):
        r = nom['contador'].get(base + ruta)
        assert r.status_code == 422 and 'periodo cerrado' in str(r.data), r.data
    r = nom['contador'].get(base + 'exportar/', {'formato': 'siigo'})
    assert r.status_code == 400 and 'aún no está disponible' in str(r.data), r.data
    assert nom['contador'].get(base + 'exportar/', {'formato': 'pdf'}).status_code == 400
    for rol in ('familia', 'administrador', 'encargado_finca'):
        assert nom[rol].get(base + 'pila/').status_code == 403, rol
        assert nom[rol].get(base + 'exportar/?formato=csv').status_code == 403, rol
    assert _fila('select (select count(*) from nomina.planilla_pila where periodo_id = %s) + '
                 '(select count(*) from nomina.exportacion_nomina where periodo_id = %s)', nom['periodo'], nom['periodo'])[0] == 0


@pytest.mark.parametrize('ruta', ['pila/', 'exportar/?formato=csv'])
def test_nom_07_agente_recibe_403(nom_06, en_finca, ruta):
    """2c: un agente que actúa por el contador no descarga (403 por SoloPersonas) y la base tampoco lo deja registrar."""
    nom = nom_06
    contador, predio = _fila("select u.id, p.predio_id from nucleo.usuario u, nomina.periodo_nomina p "
                             "where u.correo = 'contador-nom@prueba.local' and p.id = %s", nom['periodo'])
    agente = _fila("select id from ia.agente where codigo = 'asistente_contable'")[0]
    r = _agente_api('contador-nom@prueba.local', predio, agente).get(f"/api/v1/nomina/periodos/{nom['periodo']}/{ruta}")
    assert r.status_code == 403 and 'agente de IA' in str(r.data), r.data
    en_finca(predio=predio, usuario=contador, agente=agente)
    with pytest.raises(Exception, match='Un agente de IA no puede descargar la n'), transaction.atomic():
        _fila("select nomina.registrar_descarga(%s, 'csv', 'x')", nom['periodo'])


def _encender_nomina_electronica(periodo, activa=True, regimen='ordinario'):
    """Enciende (o apaga) la función nomina_electronica en la finca del periodo y fija el régimen del empleador."""
    predio = _fila('select predio_id from nomina.periodo_nomina where id = %s', periodo)[0]
    _fila("insert into nucleo.funcionalidad (predio_id, codigo, descripcion, fase, activa) "
          "values (%s, 'nomina_electronica', 'Nómina electrónica', 2, %s) "
          "on conflict (predio_id, codigo) do update set activa = excluded.activa returning id", predio, activa)
    _fila('update nucleo.predio set regimen_tributario = %s where id = %s returning id', regimen, predio)


def _pagar(nom, liquidacion, neto):
    """NOM-06 completo para una liquidación: prepara y paga el contador, aprueba la familia y, sobre el umbral, el encargado."""
    r = _preparar(nom['contador'], liquidacion, neto)
    pago = f"/api/v1/nomina/pagos-nomina/{r.data['id']}/"
    assert nom['familia'].post(pago + 'aprobar/').status_code == 200
    if neto > 3000000:
        assert nom['encargado_finca'].post(pago + 'segunda-aprobacion/').status_code == 200
    assert nom['contador'].post(pago + 'pagar/', {'referencia': f'TRF-{liquidacion}'}, format='json').status_code == 200


@pytest.fixture
def nom_08(nom_06):
    """El periodo cerrado con las dos liquidaciones pagadas, la función nomina_electronica encendida y el régimen ordinario.
    Devuelve nom con 'transmitir' (la ruta)."""
    nom = nom_06
    for liquidacion, neto in nom['liquidaciones']:
        _pagar(nom, liquidacion, neto)
    _encender_nomina_electronica(nom['periodo'])
    return {**nom, 'transmitir': f"/api/v1/nomina/periodos/{nom['periodo']}/transmitir/"}


def test_nom_08_transmitir_nomina_electronica_flujo_principal(nom_08):
    """NOM-08 de punta a punta: el contador transmite el periodo pagado -> un documento individual por trabajador, aceptado
    con CUNE, XML y respuesta. Transmitir otra vez no repite los aceptados; el CRUD es solo de lectura (405)."""
    nom = nom_08
    r = nom['contador'].post(nom['transmitir'])
    assert r.status_code == 200 and len(r.data) == 2, r.data
    assert {d['liquidacion'] for d in r.data} == {liq for liq, _ in nom['liquidaciones']}
    for d in r.data:
        assert (d['estado'], d['tipo'], d['proveedor']) == ('aceptado', 'individual', 'proveedor_tecnologico'), d
        assert d['cune'] and d['xml_url'] and d['enviado_en'] and d['respuesta']['estado'] == 'aceptado', d
    r = nom['contador'].post(nom['transmitir'])
    assert r.status_code == 200 and len(r.data) == 2, 'los aceptados no se transmiten otra vez'
    assert nom['contador'].post('/api/v1/nomina/documentos-nomina-electronica/', {}, format='json').status_code == 405
    assert len(nom['contador'].get('/api/v1/nomina/documentos-nomina-electronica/').data['results']) >= 2


def test_nom_08_alternos_y_permisos(nom_06):
    """1a función apagada o régimen por definir: 422. Una liquidación sin pagar: 422 y no se crea ningún documento.
    Familia, administrador y encargado no transmiten (403)."""
    nom = nom_06
    transmitir = f"/api/v1/nomina/periodos/{nom['periodo']}/transmitir/"
    (operaria, neto_operaria), _ = nom['liquidaciones']
    _pagar(nom, operaria, neto_operaria)
    _encender_nomina_electronica(nom['periodo'], activa=False)
    r = nom['contador'].post(transmitir)
    assert r.status_code == 422 and 'nomina_electronica' in str(r.data), r.data
    _encender_nomina_electronica(nom['periodo'], regimen='por_definir')
    r = nom['contador'].post(transmitir)
    assert r.status_code == 422 and 'gimen tributario' in str(r.data), r.data
    _encender_nomina_electronica(nom['periodo'])
    r = nom['contador'].post(transmitir)
    assert r.status_code == 422 and 'liquidaciones pagadas' in str(r.data), r.data
    assert _fila('select count(*) from nomina.documento_nomina_electronica')[0] == 0
    for rol in ('familia', 'administrador', 'encargado_finca'):
        assert nom[rol].post(transmitir).status_code == 403, rol


def test_nom_08_2a_rechazo_se_corrige_con_ajuste(nom_08, monkeypatch):
    """2a la DIAN rechaza: el documento queda rechazado con el motivo y no cambia. Transmitir otra vez crea un documento de
    ajuste solo para los rechazados, y ese sí se acepta."""
    from guayacan.facturador import FacturadorSimulado

    nom = nom_08
    original = FacturadorSimulado.emitir_nomina
    monkeypatch.setattr(FacturadorSimulado, 'emitir_nomina', lambda self, d: {'estado': 'rechazado', 'motivo': 'CUNE del trabajador inválido'})
    r = nom['contador'].post(nom['transmitir'])
    assert r.status_code == 200 and {d['estado'] for d in r.data} == {'rechazado'}, r.data
    assert r.data[0]['respuesta']['motivo'] == 'CUNE del trabajador inválido' and r.data[0]['cune'] is None
    with pytest.raises(Exception, match='no cambia'), transaction.atomic():
        _fila("update nomina.documento_nomina_electronica set estado = 'aceptado' where id = %s returning id", r.data[0]['id'])
    monkeypatch.setattr(FacturadorSimulado, 'emitir_nomina', original)
    r = nom['contador'].post(nom['transmitir'])
    assert r.status_code == 200 and len(r.data) == 4, r.data
    assert sorted((d['tipo'], d['estado']) for d in r.data) == [('ajuste', 'aceptado')] * 2 + [('individual', 'rechazado')] * 2


def test_nom_08_proveedor_caido_lo_reenvia_la_tarea(nom_08, monkeypatch):
    """Si el proveedor no responde, los documentos quedan pendientes; la tarea programada los reenvía y quedan aceptados."""
    from apps.nomina import services
    from guayacan.facturador import FacturadorSimulado

    nom = nom_08
    original = FacturadorSimulado.emitir_nomina

    def caido(self, documento):
        raise ConnectionError('proveedor caído')

    monkeypatch.setattr(FacturadorSimulado, 'emitir_nomina', caido)
    r = nom['contador'].post(nom['transmitir'])
    assert r.status_code == 200 and {d['estado'] for d in r.data} == {'pendiente'}, r.data
    monkeypatch.setattr(FacturadorSimulado, 'emitir_nomina', original)
    services.transmitir_pendientes()
    assert _fila("select bool_and(estado = 'aceptado' and cune is not null), count(*) from nomina.documento_nomina_electronica") == (True, 2)


def test_nom_08_agente_recibe_403(nom_08, en_finca):
    """Un agente que actúa por el contador no transmite (403 por SoloPersonas) y la base tampoco le deja crear documentos."""
    nom = nom_08
    contador, predio = _fila("select u.id, p.predio_id from nucleo.usuario u, nomina.periodo_nomina p "
                             "where u.correo = 'contador-nom@prueba.local' and p.id = %s", nom['periodo'])
    agente = _fila("select id from ia.agente where codigo = 'asistente_contable'")[0]
    r = _agente_api('contador-nom@prueba.local', predio, agente).post(nom['transmitir'])
    assert r.status_code == 403 and 'agente de IA' in str(r.data), r.data
    en_finca(predio=predio, usuario=contador, agente=agente)
    with pytest.raises(Exception, match='Un agente de IA no puede transmitir'), transaction.atomic():
        _fila('select nomina.preparar_documentos(%s)', nom['periodo'])
    assert _fila('select count(*) from nomina.documento_nomina_electronica')[0] == 0
