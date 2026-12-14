"""Pruebas de aceptación de los casos de uso de personal.

Cada función es la prueba del flujo principal de un caso de uso. Están marcadas con @pytest.mark.skip
(«saltar») porque el caso aún no está construido. Al construirlo:
1. Quite la línea @pytest.mark.skip.
2. Escriba la prueba del flujo principal y agregue una por cada flujo alterno de la especificación.
3. Corra pytest desde la carpeta backend (necesita la base cargada; ver INSTALAR.md)."""
import json

import pytest
from django.contrib.auth import get_user_model
from django.db import connection, transaction
from rest_framework.test import APIClient

from guayacan.autenticacion import emitir_tokens


@pytest.fixture
def per_01(en_finca):
    """Administrador y encargado con la API y dos trabajadores (Ana y Beto). Devuelve (admin, encargado, ana, beto)."""
    usuario_id, predio_id = _sql('select u.id, f.predio_id from nucleo.usuario u cross join lateral nucleo.predios_del_usuario(u.id) f order by 2, 1 limit 1')
    en_finca(predio=predio_id, usuario=usuario_id)
    clientes = []
    for rol in ('administrador', 'encargado_finca'):
        persona = _sql("insert into nucleo.usuario (nombre_completo, correo, contrasena_hash) values ('Prueba PER', %s, 'x') returning id",
                       f'{rol}-per01@prueba.local')[0]
        _sql('insert into nucleo.usuario_rol (usuario_id, rol_id) select %s, id from nucleo.rol where codigo = %s', persona, rol)
        c = APIClient()
        c.credentials(HTTP_AUTHORIZATION=f"Bearer {emitir_tokens(get_user_model().objects.get(pk=persona), predio_id)['acceso']}")
        clientes.append(c)
    trabajadores = []
    for nombre in ('Ana', 'Beto'):
        tercero = _sql("insert into terceros.tercero (tipo_persona, nombres) values ('natural', %s) returning id", nombre)[0]
        trabajadores.append(_sql("insert into terceros.empleado (tercero_id, cargo, tipo_vinculacion, fecha_ingreso) "
                                 "values (%s, 'Operario', 'jornal', '2026-01-01') returning id", tercero)[0])
    return (*clientes, *trabajadores)


def _miembros(area):
    with connection.cursor() as cur:
        cur.execute('select empleado_id, es_responsable, desde::text, hasta::text from personal.miembro_area where area_id = %s '
                    'order by desde, empleado_id', [area])
        return cur.fetchall()


def test_per_01_configurar_areas_responsabilidad_matriz_raci_flujo_principal(per_01):
    """PER-01 de punta a punta: el administrador crea el área, pone a Ana de responsable y arma la matriz RACI. 2a Beto
    entra como responsable el 1 de diciembre: la base cierra a Ana el 30 de noviembre y la deja como miembro sin serlo;
    la historia queda. El encargado consulta."""
    admin, encargado, ana, beto = per_01
    r = admin.post('/api/v1/personal/areas-responsabilidad/', {'codigo': 'PRB-PEC', 'nombre': 'Peces de prueba', 'opera_24_7': True}, format='json')
    assert r.status_code == 201, r.data
    area = r.data['id']
    miembros = '/api/v1/personal/miembros-area/'
    assert admin.post(miembros, {'area': area, 'empleado': ana, 'es_responsable': True, 'desde': '2026-01-01'}, format='json').status_code == 201
    r = admin.post(miembros, {'area': area, 'empleado': beto, 'es_responsable': True, 'desde': '2026-12-01'}, format='json')
    assert r.status_code == 201, r.data
    assert _miembros(area) == [(ana, True, '2026-01-01', '2026-11-30'), (ana, False, '2026-12-01', None), (beto, True, '2026-12-01', None)]
    rol = _sql("select id from nucleo.rol where codigo = 'encargado_finca'")[0]
    r = admin.post('/api/v1/personal/matrices-responsabilidad/', {'proceso': 'PRB-aprobar-tarea', 'rol': rol, 'responsabilidad': 'aprueba'}, format='json')
    assert r.status_code == 201, r.data
    assert encargado.get(miembros, {'area': area}).status_code == 200
    assert encargado.get('/api/v1/personal/matrices-responsabilidad/').status_code == 200


def test_per_01_alternos_y_permisos(per_01):
    """El encargado no escribe áreas, miembros ni la matriz (403). Miembros y áreas no se borran (405, y la base tampoco): el área se desactiva
    y la membresía se cierra con hasta. Cambiar el responsable por PATCH, hasta antes de desde o un responsable que empieza
    antes del vigente: 422."""
    admin, encargado, ana, beto = per_01
    r = admin.post('/api/v1/personal/areas-responsabilidad/', {'codigo': 'PRB-PEC', 'nombre': 'Peces de prueba'}, format='json')
    area = f"/api/v1/personal/areas-responsabilidad/{r.data['id']}/"
    miembros = '/api/v1/personal/miembros-area/'
    r = admin.post(miembros, {'area': r.data['id'], 'empleado': ana, 'es_responsable': True, 'desde': '2026-06-01'}, format='json')
    miembro = f"{miembros}{r.data['id']}/"
    assert encargado.post('/api/v1/personal/areas-responsabilidad/', {'codigo': 'PRB-X', 'nombre': 'X'}, format='json').status_code == 403
    assert encargado.patch(miembro, {'hasta': '2026-12-31'}, format='json').status_code == 403
    rol = _sql("select id from nucleo.rol where codigo = 'encargado_finca'")[0]
    assert encargado.post('/api/v1/personal/matrices-responsabilidad/', {'proceso': 'X', 'rol': rol, 'responsabilidad': 'informado'},
                          format='json').status_code == 403
    r = admin.post(miembros, {'area': r.data['area'], 'empleado': beto, 'es_responsable': True, 'desde': '2026-05-01'}, format='json')
    assert r.status_code == 422 and 'debe empezar' in str(r.data), r.data
    r = admin.patch(miembro, {'es_responsable': False}, format='json')
    assert r.status_code == 422 and 'agregue un miembro nuevo' in str(r.data), r.data
    assert admin.patch(miembro, {'hasta': '2026-05-01'}, format='json').status_code == 422
    assert admin.delete(miembro).status_code == 405 and admin.delete(area).status_code == 405  # el CRUD no borra
    for tabla, mensaje in (('miembro_area', 'no se borran'), ('area_responsabilidad', 'activa = false')):
        with pytest.raises(Exception, match=mensaje), transaction.atomic():  # ni por fuera de la API
            _sql(f"delete from personal.{tabla} where id = %s", int((miembro if tabla == 'miembro_area' else area).split('/')[-2]))
    assert admin.patch(miembro, {'hasta': '2026-12-31'}, format='json').status_code == 200
    r = admin.patch(area, {'activa': False}, format='json')
    assert r.status_code == 200 and r.data['activa'] is False, r.data


PLANTILLAS = '/api/v1/personal/plantillas-tarea/'


def _tareas_de(plantilla, fecha):
    """Tareas que generó la plantilla ese día, con sus pasos en orden."""
    return _sql("select count(*), (select array_agg(p.descripcion order by p.orden) from personal.paso_tarea p join personal.tarea t "
                "on t.id = p.tarea_id where t.plantilla_tarea_id = %s and t.fecha = %s) from personal.tarea "
                "where plantilla_tarea_id = %s and fecha = %s", plantilla, fecha, plantilla, fecha)


def test_per_02_definir_plan_labores_flujo_principal(per_01):
    """PER-02 de punta a punta: el encargado crea una cosecha semanal (lunes) a destajo con área, competencia y pasos, y una
    labor única; la generación del día (PER-03) las crea con su lista de chequeo solo en sus días. 1a inactiva, deja de
    generar. El administrador también define el plan."""
    admin, encargado, _, _ = per_01
    area = _sql("insert into personal.area_responsabilidad (codigo, nombre) values ('PRB-PLA', 'Platanera de prueba') returning id")[0]
    competencia = _sql("insert into formacion.competencia (codigo, nombre) values ('PRB-COS', 'Cosecha') returning id")[0]
    r = encargado.post(PLANTILLAS, {'codigo': 'PRB-COS-PLA', 'nombre': 'Cosecha de plátano', 'proceso': 'cosecha', 'recurrencia': 'semanal',
                       'dias_semana': [1], 'hora_limite': '15:00', 'area': area, 'competencia': competencia, 'forma_pago': 'destajo',
                       'valor_unitario': '500', 'unidad_destajo': 'kg', 'pasos': ['Revisar racimos', 'Cortar y pesar']}, format='json')
    assert r.status_code == 201, r.data
    semanal = r.data['id']
    r = admin.post(PLANTILLAS, {'codigo': 'PRB-PODA', 'nombre': 'Poda de cerca viva', 'proceso': 'mantenimiento', 'recurrencia': 'unica',
                   'fecha_unica': '2027-01-05', 'forma_pago': 'jornal', 'valor_unitario': '70000'}, format='json')
    assert r.status_code == 201, r.data
    unica = r.data['id']
    for fecha in ('2027-01-04', '2027-01-05'):  # lunes y martes
        _sql('select personal.generar_tareas_del_dia(%s)', fecha)
    assert _tareas_de(semanal, '2027-01-04') == (1, ['Revisar racimos', 'Cortar y pesar'])
    assert _tareas_de(semanal, '2027-01-05')[0] == 0 and _tareas_de(unica, '2027-01-04')[0] == 0
    assert _tareas_de(unica, '2027-01-05')[0] == 1
    assert _sql('select area_id from personal.tarea where plantilla_tarea_id = %s', semanal)[0] == area
    assert encargado.patch(f'{PLANTILLAS}{semanal}/', {'activa': False}, format='json').status_code == 200
    _sql('select personal.generar_tareas_del_dia(%s)', '2027-01-11')
    assert _tareas_de(semanal, '2027-01-11')[0] == 0, 'la plantilla inactiva ya no genera'


@pytest.mark.parametrize('cambio, mensaje', [
    ({'recurrencia': 'semanal'}, 'semanal necesita sus d'),
    ({'recurrencia': 'semanal', 'dias_semana': [0, 8]}, 'semanal necesita sus d'),
    ({'recurrencia': 'unica'}, 'fecha de la tarea'),
    ({'forma_pago': 'jornal'}, 'necesita el valor unitario'),
    ({'forma_pago': 'destajo', 'valor_unitario': '500'}, 'unidad que se paga'),
    ({'pasos': [{'paso': 'x'}]}, 'lista de textos'),
])
def test_per_02_plantilla_incompleta_422(per_01, cambio, mensaje):
    """La base no deja guardar una plantilla que la generación o la prenómina no podrían usar: 422 con el motivo."""
    _, encargado, _, _ = per_01
    r = encargado.post(PLANTILLAS, {'codigo': 'PRB-X', 'nombre': 'X', 'proceso': 'x', 'recurrencia': 'diaria', **cambio}, format='json')
    assert r.status_code == 422 and mensaje in str(r.data), r.data


def test_per_02_sin_permiso_403(per_01):
    """Un operario consulta el plan pero no lo cambia (403)."""
    _, _, ana, _ = per_01
    operario = _cliente_de(ana)
    assert operario.get(PLANTILLAS).status_code == 200
    assert operario.post(PLANTILLAS, {'codigo': 'PRB-X', 'nombre': 'X', 'proceso': 'x', 'recurrencia': 'diaria'}, format='json').status_code == 403


GENERAR_DIA = '/api/v1/personal/tareas/generar-dia/'


def test_per_03_generar_tareas_dia_flujo_principal(per_01, en_finca):
    """PER-03 de punta a punta: el encargado genera a mano un día futuro; salen las tareas del plan pendientes, sin asignar y
    con sus pasos; generar otra vez no duplica. 2a: un agente no las asigna."""
    _, encargado, ana, _ = per_01
    fecha = _sql("select (current_date + 30)::text")[0]
    r = encargado.post(PLANTILLAS, {'codigo': 'PRB-ABONO', 'nombre': 'Abonar el huerto', 'proceso': 'cultivo', 'recurrencia': 'unica',
                                    'fecha_unica': fecha, 'pasos': ['Preparar compost', 'Repartir']}, format='json')
    assert r.status_code == 201, r.data
    plantilla = r.data['id']
    r = encargado.post(GENERAR_DIA, {'fecha': fecha}, format='json')
    assert r.status_code == 200 and r.data['creadas'] >= 1, r.data
    assert _tareas_de(plantilla, fecha) == (1, ['Preparar compost', 'Repartir'])
    tarea, estado, empleado = _sql('select id, estado, empleado_id from personal.tarea where plantilla_tarea_id = %s', plantilla)
    assert estado == 'pendiente' and empleado is None
    r = encargado.post(GENERAR_DIA, {'fecha': fecha}, format='json')
    assert r.status_code == 200 and r.data['creadas'] == 0, 'generar dos veces el mismo día no duplica'
    assert encargado.post(GENERAR_DIA, format='json').status_code == 200  # sin fecha: hoy
    usuario_id, predio_id = _sql('select u.id, f.predio_id from nucleo.usuario u cross join lateral nucleo.predios_del_usuario(u.id) f order by 2, 1 limit 1')
    en_finca(predio=predio_id, usuario=usuario_id, agente=_sql('select min(id) from ia.agente')[0])
    with pytest.raises(Exception, match='no las asigna'), transaction.atomic():
        _sql('update personal.tarea set empleado_id = %s where id = %s', ana, tarea)


def test_per_03_dia_pasado_y_permisos(per_01):
    """Un día pasado no se genera (400). El administrador también genera; el operario no (403)."""
    admin, encargado, ana, _ = per_01
    r = encargado.post(GENERAR_DIA, {'fecha': _sql("select (current_date - 1)::text")[0]}, format='json')
    assert r.status_code == 400 and 'de hoy en adelante' in str(r.data), r.data
    assert admin.post(GENERAR_DIA, format='json').status_code == 200
    assert _cliente_de(ana).post(GENERAR_DIA, format='json').status_code == 403


CRONOGRAMAS = '/api/v1/personal/cronogramas/'


def _cronograma(cliente, empleados, dias_trabajo=6, fin='14:00'):
    """Área de ordeño que necesita 1 persona de 6:00 a 18:00 y un cronograma de la semana que viene (lunes a domingo) con
    los empleados en un patrón semanal de 6:00 a 14:00 (los demás días, descanso). Devuelve (id, lunes)."""
    area = _sql("insert into personal.area_responsabilidad (codigo, nombre) values ('PRB-ORD', 'Ordeño') returning id")[0]
    _sql("insert into personal.requerimiento_cobertura (area_id, hora_inicio, hora_fin, personas_min) values (%s, '06:00', '18:00', 1)", area)
    patron = _sql("insert into personal.patron_turno (codigo, nombre, tipo) values ('PRB-SEM', 'Mañanas', 'semanal') returning id")[0]
    _sql("insert into personal.patron_turno_detalle (patron_id, dia_ciclo, hora_inicio, hora_fin, tipo) "
         "select %s, d, case when d <= %s then '06:00'::time end, case when d <= %s then %s::time end, "
         "case when d <= %s then 'diurno' else 'descanso' end from generate_series(1, 7) d", patron, dias_trabajo, dias_trabajo, fin, dias_trabajo)
    lunes = _sql("select (current_date + 8 - extract(isodow from current_date)::int)::text")[0]
    r = cliente.post(CRONOGRAMAS, {'nombre': 'Ordeño de prueba', 'area': area, 'desde': lunes,
                                   'hasta': _sql('select (%s::date + 6)::text', lunes)[0]}, format='json')
    assert r.status_code == 201, r.data
    cronograma = r.data['id']
    for empleado in empleados:
        r = cliente.post('/api/v1/personal/asignaciones-patron/', {'cronograma': cronograma, 'empleado': empleado, 'patron': patron},
                         format='json')
        assert r.status_code == 201, r.data
    return cronograma, lunes


def test_per_07_cronograma_flujo_principal(per_01):
    """PER-07 de punta a punta: el encargado arma la semana de ordeño, genera los turnos, ve los huecos (14:00 a 18:00 y el
    domingo); 5a con huecos no publica; 4 agrega una tarde y publica con permitir_huecos (5b): quedan las advertencias. Ya
    publicado no se regenera (422) ni cambia el estado por el CRUD; publicar otra vez no cambia nada. Se cierra y ya no cambia."""
    _, encargado, ana, beto = per_01
    cronograma, lunes = _cronograma(encargado, [ana, beto])
    r = encargado.post(f'{CRONOGRAMAS}{cronograma}/generar/')
    assert r.status_code == 200 and r.data['creados'] == 14, r.data  # 2 personas × 7 días (6 de trabajo y 1 de descanso)
    assert _sql("select sum(horas) from personal.turno where cronograma_id = %s and empleado_id = %s", cronograma, ana)[0] == 48
    r = encargado.post(f'{CRONOGRAMAS}{cronograma}/generar/')
    assert r.status_code == 200 and r.data['creados'] == 0, r.data  # no repite turnos
    huecos = encargado.get(f'{CRONOGRAMAS}{cronograma}/huecos/').data
    assert len(huecos) == 6 * 4 + 12 and str(huecos[0]['hora']).startswith('14:00'), huecos[:2]
    r = encargado.post(f'{CRONOGRAMAS}{cronograma}/publicar/', format='json')
    assert r.status_code == 422 and 'Falta cobertura' in str(r.data), r.data
    r = encargado.post('/api/v1/personal/turnos/', {'empleado': beto, 'fecha': lunes, 'hora_inicio': '14:00', 'hora_fin': '18:00',
                                                   'area': _sql('select area_id from personal.cronograma where id = %s', cronograma)[0],
                                                   'cronograma': cronograma}, format='json')
    assert r.status_code == 422 and 'descanso' in str(r.data), 'pegado al turno de la mañana: menos de 10 h de descanso (4a)'
    r = encargado.post('/api/v1/personal/turnos/', {'empleado': ana, 'fecha': lunes, 'hora_inicio': '10:00', 'hora_fin': '12:00',
                                                   'tipo': 'nocturno', 'cronograma': cronograma}, format='json')
    assert r.status_code == 422 and 'se cruza' in str(r.data), 'encima de su turno de la mañana (4a)'
    r = encargado.post(f'{CRONOGRAMAS}{cronograma}/publicar/', {'permitir_huecos': True}, format='json')
    assert r.status_code == 200 and r.data['estado'] == 'publicado' and r.data['publicado_por'], r.data
    assert len(r.data['huecos']) == 36, 'los huecos aceptados quedan como advertencia (5b)'
    assert _sql("select count(*) from nucleo.evento_salida where tipo_evento = 'personal.cronograma_publicado' and entidad_id = %s", cronograma)[0] == 1
    r = encargado.post(f'{CRONOGRAMAS}{cronograma}/generar/')
    assert r.status_code == 422 and 'borrador' in str(r.data), r.data
    assert encargado.patch(f'{CRONOGRAMAS}{cronograma}/', {'estado': 'borrador'}, format='json').data['estado'] == 'publicado'
    assert encargado.post(f'{CRONOGRAMAS}{cronograma}/publicar/', format='json').status_code == 200
    assert _sql("select count(*) from nucleo.evento_salida where tipo_evento = 'personal.cronograma_publicado' and entidad_id = %s", cronograma)[0] == 1
    r = encargado.post(f'{CRONOGRAMAS}{cronograma}/cerrar/')
    assert r.status_code == 200 and r.data['estado'] == 'cerrado', r.data
    r = encargado.post(f'{CRONOGRAMAS}{cronograma}/cerrar/')
    assert r.status_code == 422 and 'cerrado' in str(r.data), 'cerrado ya no cambia'


def test_per_07_turno_de_noche_y_sin_descanso(per_01):
    """3a: el turno de 22:00 a 6:00 cuenta 8 horas el día en que empieza. 5a: quien trabaja los 7 días no deja publicar."""
    _, encargado, ana, _ = per_01
    cronograma, lunes = _cronograma(encargado, [ana], dias_trabajo=7, fin='12:00')
    assert encargado.post(f'{CRONOGRAMAS}{cronograma}/generar/').data['creados'] == 7
    r = encargado.post(f'{CRONOGRAMAS}{cronograma}/publicar/', {'permitir_huecos': True}, format='json')
    assert r.status_code == 422 and 'descanso' in str(r.data), r.data
    lunes_siguiente = _sql('select (%s::date + 7)::text', lunes)[0]
    r = encargado.post('/api/v1/personal/turnos/', {'empleado': ana, 'fecha': lunes_siguiente, 'hora_inicio': '22:00', 'hora_fin': '06:00',
                                                   'tipo': 'nocturno'}, format='json')
    assert r.status_code == 201 and float(r.data['horas']) == 8, r.data


def test_per_07_permisos(per_01):
    """El operario ve los huecos pero no genera, publica ni cierra (403). Un borrador no se cierra (422)."""
    _, encargado, ana, _ = per_01
    cronograma, _ = _cronograma(encargado, [ana])
    operario = _cliente_de(ana)
    assert operario.get(f'{CRONOGRAMAS}{cronograma}/huecos/').status_code == 200
    assert operario.post(f'{CRONOGRAMAS}{cronograma}/generar/').status_code == 403
    assert operario.post(f'{CRONOGRAMAS}{cronograma}/publicar/', format='json').status_code == 403
    assert operario.post(f'{CRONOGRAMAS}{cronograma}/cerrar/').status_code == 403
    r = encargado.post(f'{CRONOGRAMAS}{cronograma}/cerrar/')
    assert r.status_code == 422 and 'solo se cierra uno publicado' in str(r.data), r.data


def _sql(consulta, *params):
    with connection.cursor() as cur:
        cur.execute(consulta, params)
        return cur.fetchone() if cur.description else None


@pytest.fixture
def per(en_finca):
    """Encargado con token, un área con Ana (miembro) y Beto (fuera del área), y una tarea del área para el 5 de diciembre."""
    usuario_id, predio_id = _sql('select u.id, f.predio_id from nucleo.usuario u cross join lateral nucleo.predios_del_usuario(u.id) f order by 2, 1 limit 1')
    en_finca(predio=predio_id, usuario=usuario_id)

    def empleado(nombre):
        tercero = _sql("insert into terceros.tercero (tipo_persona, tipo_documento, numero_documento, nombres) "
                       "values ('natural', 'CC', %s, %s) returning id", f'PRB-{nombre}', nombre)[0]
        return _sql("insert into terceros.empleado (tercero_id, cargo, tipo_vinculacion, fecha_ingreso) "
                    "values (%s, 'Operario', 'jornal', '2026-01-01') returning id", tercero)[0]

    ana, beto = empleado('Ana'), empleado('Beto')
    area = _sql("insert into personal.area_responsabilidad (codigo, nombre) values ('PRB-AVI', 'Avícola de prueba') returning id")[0]
    _sql("insert into personal.miembro_area (area_id, empleado_id, desde) values (%s, %s, '2026-01-01')", area, ana)
    cliente = APIClient()
    tokens = emitir_tokens(get_user_model().objects.get(pk=usuario_id), predio_id)
    cliente.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['acceso']}")
    r = cliente.post('/api/v1/personal/tareas/', {'titulo': 'Recoger huevos galpón 1', 'fecha': '2026-12-05', 'area': area,
                     'prioridad': 'media', 'origen': 'manual', 'estado': 'pendiente'}, format='json')
    assert r.status_code == 201, r.data
    return cliente, r.data['id'], ana, beto


def _asignar(cliente, tarea_id, **datos):
    return cliente.patch(f'/api/v1/personal/tareas/{tarea_id}/', datos, format='json')


def _cuadrilla(*miembros):
    cuadrilla = _sql("insert into personal.cuadrilla (codigo, nombre) values ('PRB-C1', 'Cuadrilla de prueba') returning id")[0]
    for m in miembros:
        _sql("insert into personal.cuadrilla_miembro (cuadrilla_id, empleado_id, desde) values (%s, %s, '2026-01-01')", cuadrilla, m)
    return cuadrilla


def test_per_04_asignar_tarea_flujo_principal(per):
    """PER-04 · El encargado asigna a una persona del área disponible; la base lo acepta y sale el aviso para la PWA"""
    cliente, tarea, ana, _ = per
    r = _asignar(cliente, tarea, empleado=ana)
    assert (r.status_code, r.data['empleado']) == (200, ana)
    carga = _sql("select carga from nucleo.evento_salida where tipo_evento = 'personal.tarea_asignada' and entidad_id = %s", tarea)[0]
    assert json.loads(carga)['empleado_id'] == ana


def test_per_04_trabajador_de_vacaciones_no_disponible(per):
    """3b: de vacaciones (o en día de descanso) no está disponible"""
    cliente, tarea, ana, _ = per
    _sql("insert into personal.ausencia (empleado_id, tipo, desde, hasta) values (%s, 'vacaciones', '2026-12-01', '2026-12-10')", ana)
    r = _asignar(cliente, tarea, empleado=ana)
    assert r.status_code == 422
    assert 'disponible' in r.data['detalle']


def test_per_04_fuera_del_area_responde_422(per):
    """3c: no es del área de responsabilidad de la tarea"""
    cliente, tarea, _, beto = per
    r = _asignar(cliente, tarea, empleado=beto)
    assert r.status_code == 422
    assert 'de responsabilidad' in r.data['detalle']  # sin tildes: la base local tiene las originales mal codificadas


def test_per_04_sin_habilitacion_responde_422(per):
    """3a: la plantilla exige un curso que el trabajador no tiene"""
    cliente, tarea, ana, _ = per
    competencia = _sql("insert into formacion.competencia (codigo, nombre) values ('PRB-BIO', 'Bioseguridad') returning id")[0]
    plantilla = _sql("insert into personal.plantilla_tarea (codigo, nombre, proceso, recurrencia, competencia_id) "
                     "values ('PRB-HUE', 'Recoger huevos', 'avicola', 'diaria', %s) returning id", competencia)[0]
    assert _asignar(cliente, tarea, plantilla_tarea=plantilla).status_code == 200
    r = _asignar(cliente, tarea, empleado=ana)
    assert r.status_code == 422
    assert 'habilitado' in r.data['detalle']


def test_per_04_persona_y_cuadrilla_a_la_vez_no(per):
    """2a: persona y cuadrilla a la vez no se permite (CHECK)"""
    cliente, tarea, ana, _ = per
    r = _asignar(cliente, tarea, empleado=ana, cuadrilla=_cuadrilla(ana))
    assert (r.status_code, r.data['codigo']) == (422, 'valor_invalido')


def test_per_04_cuadrilla_revisa_cada_miembro(per):
    """Migración 003: la cuadrilla cumple disponibilidad y área miembro por miembro"""
    cliente, tarea, ana, beto = per
    cuadrilla = _cuadrilla(ana, beto)
    r = _asignar(cliente, tarea, cuadrilla=cuadrilla)
    assert r.status_code == 422
    assert f'{beto} de la cuadrilla no pertenece' in r.data['detalle']
    _sql("update personal.cuadrilla_miembro set hasta = '2026-11-30' where empleado_id = %s", beto)
    _sql("insert into personal.ausencia (empleado_id, tipo, desde, hasta) values (%s, 'permiso', '2026-12-05', '2026-12-05')", ana)
    r = _asignar(cliente, tarea, cuadrilla=cuadrilla)
    assert r.status_code == 422
    assert f'{ana} de la cuadrilla no est' in r.data['detalle']


def test_per_04_no_se_aprueba_por_el_crud(per):
    """Hueco cerrado: el PATCH no pone estado aprobada ni elige quién aprobó"""
    cliente, tarea, _, _ = per
    r = _asignar(cliente, tarea, estado='aprobada')
    assert r.status_code == 400
    assert 'aprobar' in str(r.data['estado'])
    r = _asignar(cliente, tarea, aprobado_por=1, iniciada_en='2026-12-05T06:00:00-05:00')
    assert (r.status_code, r.data['aprobado_por'], r.data['iniciada_en']) == (200, None, None)


def test_per_04_candidatos_del_area_disponibles(per):
    """Paso 1: los candidatos son los del área, disponibles y habilitados ese día"""
    cliente, tarea, ana, beto = per
    r = cliente.get(f'/api/v1/personal/tareas/{tarea}/candidatos/')
    assert r.status_code == 200
    ids = [c['empleado'] for c in r.data]
    assert ana in ids and beto not in ids
    _sql("insert into personal.ausencia (empleado_id, tipo, desde, hasta) values (%s, 'vacaciones', '2026-12-01', '2026-12-10')", ana)
    assert ana not in [c['empleado'] for c in cliente.get(f'/api/v1/personal/tareas/{tarea}/candidatos/').data]


def _cliente_de(empleado_id, rol='operario_granja'):
    """El trabajador inicia sesión con su propio usuario (por defecto operario: sin permiso para asignar ni aprobar)."""
    tercero, predio = _sql('select tercero_id, predio_id from terceros.empleado where id = %s', empleado_id)
    usuario = _sql("insert into nucleo.usuario (nombre_completo, correo, contrasena_hash, tercero_id) "
                   "values ('Trabajador de prueba', %s, 'x', %s) returning id", f'prb{empleado_id}{rol}@guayacan.local', tercero)[0]
    _sql("insert into nucleo.usuario_rol (usuario_id, rol_id) select %s, id from nucleo.rol where codigo = %s", usuario, rol)
    cliente = APIClient()
    tokens = emitir_tokens(get_user_model().objects.get(pk=usuario), predio)
    cliente.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['acceso']}")
    return cliente


@pytest.fixture
def ejecucion(per):
    """La tarea de PER-04 asignada a Ana, con un paso; Ana y Beto (no asignado) con su propia sesión."""
    encargado, tarea, ana, beto = per
    assert _asignar(encargado, tarea, empleado=ana).status_code == 200
    r = encargado.post(f'/api/v1/personal/tareas/{tarea}/pasos/', {'tarea': tarea, 'orden': 1, 'descripcion': 'Desinfectar botas'},
                       format='json')
    assert r.status_code == 201, r.data
    return tarea, r.data['id'], _cliente_de(ana), _cliente_de(beto)


def test_per_05_ejecutar_tarea_evidencia_flujo_principal(ejecucion):
    """PER-05 · Ana inicia, marca el paso con una novedad, deja el video y termina con la cantidad; sale el aviso al aprobador"""
    tarea, paso, ana, _ = ejecucion
    r = _asignar(ana, tarea, estado='en_curso')
    assert (r.status_code, r.data['estado'], r.data['iniciada_en'] is not None) == (200, 'en_curso', True), r.data
    r = ana.patch(f'/api/v1/personal/tareas/{tarea}/pasos/{paso}/', {'hecho': True, 'observacion': 'Sin cal en el pediluvio'}, format='json')
    assert (r.status_code, r.data['hecho'], r.data['hecho_en'] is not None) == (200, True, True), r.data
    r = ana.post(f'/api/v1/personal/tareas/{tarea}/evidencias/', {'tarea': tarea, 'tipo': 'video',
                 'archivo_url': 'https://minio.local/evidencias/siembra.mp4'}, format='json')
    assert r.status_code == 201, r.data
    r = _asignar(ana, tarea, estado='terminada', cantidad=380)
    assert (r.status_code, r.data['estado'], r.data['terminada_en'] is not None) == (200, 'terminada', True), r.data
    carga = _sql("select carga from nucleo.evento_salida where tipo_evento = 'personal.tarea_terminada' and entidad_id = %s", tarea)[0]
    assert json.loads(carga)['cantidad'] == 380


def test_per_05_trabajador_no_asignado_recibe_403(ejecucion):
    """Quién ejecuta: Beto no está asignado; iniciar la tarea responde 403 y la tarea sigue pendiente"""
    tarea, _, _, beto = ejecucion
    r = _asignar(beto, tarea, estado='en_curso')
    assert (r.status_code, r.data['codigo']) == (403, 'sin_permiso')
    assert _sql('select estado from personal.tarea where id = %s', tarea) == ('pendiente',)


def test_per_05_no_asignado_tampoco_sin_conexion(ejecucion):
    """La regla está en la base: por la sincronización sin conexión Beto tampoco la inicia"""
    tarea, _, _, beto = ejecucion
    r = beto.post('/api/v1/sincronizacion/lote/', {'registros': [{
        'tabla': 'personal.tarea', 'operacion': 'actualizar', 'id': tarea, 'id_cliente': '0193a1b2-0000-7000-8000-000000000001',
        'capturado_en': '2026-11-19T06:00:00-05:00', 'datos': {'estado': 'en_curso'}}]}, format='json')
    assert r.data['resultados'][0]['estado'] == 'rechazado'
    assert 'Solo el trabajador asignado' in r.data['resultados'][0]['detalle']


def test_per_05_evidencia_solo_en_tarea_iniciada(ejecucion):
    """Una tarea pendiente todavía no recibe evidencias"""
    tarea, _, ana, _ = ejecucion
    r = ana.post(f'/api/v1/personal/tareas/{tarea}/evidencias/', {'tarea': tarea, 'tipo': 'foto',
                 'archivo_url': 'https://minio.local/evidencias/1.jpg'}, format='json')
    assert r.status_code == 422
    assert 'en curso o terminada' in r.data['detalle']


def test_per_05_miembro_de_la_cuadrilla_la_ejecuta(per):
    """La tarea asignada a una cuadrilla la inicia cualquiera de sus miembros"""
    encargado, tarea, ana, _ = per
    assert _asignar(encargado, tarea, cuadrilla=_cuadrilla(ana)).status_code == 200
    assert _asignar(_cliente_de(ana), tarea, estado='en_curso').status_code == 200


@pytest.fixture
def revision(per):
    """La tarea asignada a Ana y terminada por ella misma, lista para que el encargado la revise."""
    encargado, tarea, ana, beto = per
    assert _asignar(encargado, tarea, empleado=ana).status_code == 200
    cliente_ana = _cliente_de(ana)
    assert _asignar(cliente_ana, tarea, estado='en_curso').status_code == 200
    assert _asignar(cliente_ana, tarea, estado='terminada', cantidad=380).status_code == 200
    return encargado, tarea, ana, beto, cliente_ana


def _revisar(cliente, tarea, accion, **datos):
    return cliente.post(f'/api/v1/personal/tareas/{tarea}/{accion}/', datos, format='json')


def _aviso(tipo, tarea):
    fila = _sql('select carga from nucleo.evento_salida where tipo_evento = %s and entidad_id = %s', tipo, tarea)
    return json.loads(fila[0]) if fila else None


def test_per_06_aprobar_devolver_tarea_flujo_principal(revision):
    """PER-06 · El encargado aprueba: queda quién y cuándo, sale el aviso al trabajador y la tarea ya no se edita"""
    encargado, tarea, ana, _, _ = revision
    r = _revisar(encargado, tarea, 'aprobar')
    assert (r.status_code, r.data['estado'], r.data['aprobado_por'] is not None, r.data['aprobado_en'] is not None) == (
        200, 'aprobada', True, True), r.data
    assert _aviso('personal.tarea_aprobada', tarea)['empleado_id'] == ana
    r = _asignar(encargado, tarea, cantidad=400)
    assert r.status_code == 422
    assert 'no se edita' in r.data['detalle']


def test_per_06_devolver_exige_motivo_y_el_trabajador_la_retoma(revision):
    """2a: devolver sin motivo no se permite; con motivo queda devuelta, avisa y el trabajador la retoma en curso"""
    encargado, tarea, _, _, cliente_ana = revision
    assert _revisar(encargado, tarea, 'devolver').status_code == 400
    r = _revisar(encargado, tarea, 'devolver', motivo='Faltan los huevos del nido 4')
    assert (r.status_code, r.data['estado'], r.data['comentario_revision']) == (200, 'devuelta', 'Faltan los huevos del nido 4')
    assert _aviso('personal.tarea_devuelta', tarea)['motivo'] == 'Faltan los huevos del nido 4'
    assert _asignar(cliente_ana, tarea, estado='en_curso').status_code == 200


def test_per_06_sin_permiso_responde_403(revision):
    """2c: un operario sin permiso ni responsabilidad del área no aprueba"""
    _, tarea, _, beto, _ = revision
    r = _revisar(_cliente_de(beto), tarea, 'aprobar')
    assert (r.status_code, r.data['codigo']) == (403, 'sin_permiso')
    assert _sql('select estado from personal.tarea where id = %s', tarea) == ('terminada',)


def test_per_06_nadie_aprueba_su_propia_tarea(revision):
    """2b: aunque Ana tenga el rol de encargada, no aprueba la tarea que ella ejecutó (403)"""
    _, tarea, ana, _, _ = revision
    r = _revisar(_cliente_de(ana, rol='encargado_finca'), tarea, 'aprobar')
    assert (r.status_code, r.data['detalle']) == (403, 'Nadie aprueba su propia tarea')


def test_per_06_la_cuadrilla_tampoco_se_aprueba(per):
    """Migración 006: un miembro de la cuadrilla asignada no aprueba la tarea de su cuadrilla"""
    encargado, tarea, ana, beto = per
    _sql('insert into personal.miembro_area (area_id, empleado_id, desde) select area_id, %s, %s from personal.tarea where id = %s',
         beto, '2026-01-01', tarea)
    assert _asignar(encargado, tarea, cuadrilla=_cuadrilla(ana, beto)).status_code == 200
    cliente_ana = _cliente_de(ana)
    assert _asignar(cliente_ana, tarea, estado='en_curso').status_code == 200
    assert _asignar(cliente_ana, tarea, estado='terminada').status_code == 200
    r = _revisar(_cliente_de(beto, rol='encargado_finca'), tarea, 'aprobar')
    assert (r.status_code, r.data['detalle']) == (403, 'Nadie aprueba su propia tarea')


def test_per_06_solo_se_revisa_una_tarea_terminada(per):
    """Una tarea pendiente todavía no se aprueba"""
    encargado, tarea, _, _ = per
    r = _revisar(encargado, tarea, 'aprobar')
    assert r.status_code == 422
    assert 'terminada' in r.data['detalle']


def test_per_08_disponibilidad_y_ausencias(per_01):
    """PER-08 de punta a punta: Ana marca su disponibilidad (la de Beto no: 403; el encargado sí). El encargado registra
    sus vacaciones sobre un turno ya programado: queda aprobada por él y se avisa para reasignar (2a); desde ahí la base
    no deja programarle turnos ni asignarle tareas esos días. El operario no registra ausencias (403)."""
    _, encargado, ana, beto = per_01
    operario = _cliente_de(ana)
    disponible = {'dia_semana': 1, 'hora_inicio': '06:00', 'hora_fin': '14:00', 'preferencia': 'preferido'}
    r = operario.post('/api/v1/personal/disponibilidades/', {'empleado': ana, **disponible}, format='json')
    assert r.status_code == 201, r.data
    assert operario.patch(f"/api/v1/personal/disponibilidades/{r.data['id']}/", {'preferencia': 'disponible'}, format='json').status_code == 200
    assert operario.post('/api/v1/personal/disponibilidades/', {'empleado': beto, **disponible}, format='json').status_code == 403
    assert encargado.post('/api/v1/personal/disponibilidades/', {'empleado': beto, **disponible}, format='json').status_code == 201
    dia = _sql('select (current_date + 20)::text')[0]
    r = encargado.post('/api/v1/personal/turnos/', {'empleado': ana, 'fecha': dia, 'hora_inicio': '06:00', 'hora_fin': '14:00'}, format='json')
    assert r.status_code == 201, r.data
    turno = r.data['id']
    vacaciones = {'empleado': ana, 'tipo': 'vacaciones', 'desde': dia, 'hasta': _sql('select (%s::date + 2)::text', dia)[0]}
    assert operario.post('/api/v1/personal/ausencias/', vacaciones, format='json').status_code == 403
    r = encargado.post('/api/v1/personal/ausencias/', {**vacaciones, 'aprobada_por': None}, format='json')
    assert r.status_code == 201 and r.data['aprobada_por'], r.data
    carga = _sql("select carga from nucleo.evento_salida where tipo_evento = 'personal.ausencia_con_turnos' and entidad_id = %s", r.data['id'])[0]
    assert [t['id'] for t in (json.loads(carga) if isinstance(carga, str) else carga)['turnos']] == [turno]
    r = encargado.post('/api/v1/personal/turnos/', {'empleado': ana, 'fecha': vacaciones['hasta'], 'hora_inicio': '06:00',
                                                   'hora_fin': '14:00'}, format='json')
    assert r.status_code == 422 and 'ausencia' in str(r.data), r.data
    with pytest.raises(Exception, match='no está disponible'), transaction.atomic():
        _sql("insert into personal.tarea (titulo, fecha, empleado_id) values ('Ronda', %s, %s)", dia, ana)



JORNADAS = '/api/v1/personal/jornadas/'


def _porteria(empleado, sentido, horas_atras=0):
    """El carné en portería (AGD-04): la entrada abre la jornada y la salida la cierra."""
    _sql("insert into agenda.registro_acceso (sentido, tipo, metodo, empleado_id, ocurrido_en) "
         "values (%s, 'persona', 'carne_qr', %s, now() - make_interval(hours => %s))", sentido, empleado, horas_atras)
    return _sql('select id from personal.jornada where empleado_id = %s order by id desc limit 1', empleado)[0]


def test_per_09_jornada_flujo_principal(per_01):
    """PER-09 de punta a punta: Ana entra con el carné y sale; la base calcula las horas y el encargado aprueba. 2a: Beto
    olvidó marcar la salida; abierta no se aprueba (422) y el encargado la cierra a mano solo con observación. Aprobada
    ya no se edita ni se aprueba otra vez (422). No hay POST: la jornada nace en portería."""
    _, encargado, ana, beto = per_01
    _porteria(ana, 'entrada', 8)
    jornada = _porteria(ana, 'salida')
    r = encargado.post(f'{JORNADAS}{jornada}/aprobar/')
    assert r.status_code == 200 and r.data['aprobada_por'] and r.data['metodo_registro'] == 'qr', r.data
    assert float(r.data['horas']) == 8
    assert encargado.post(f'{JORNADAS}{jornada}/aprobar/').status_code == 422
    assert encargado.patch(f'{JORNADAS}{jornada}/', {'labor': 'Otra'}, format='json').status_code == 422
    abierta = _porteria(beto, 'entrada', 9)
    r = encargado.post(f'{JORNADAS}{abierta}/aprobar/')
    assert r.status_code == 422 and 'sigue abierta' in str(r.data), r.data
    salida = _sql("select (now() - interval '1 hour')::text")[0]
    r = encargado.patch(f'{JORNADAS}{abierta}/', {'salida': salida}, format='json')
    assert r.status_code == 422 and 'observaci' in str(r.data), r.data
    r = encargado.patch(f'{JORNADAS}{abierta}/', {'salida': salida, 'observacion': 'Olvidó marcar la salida'}, format='json')
    assert r.status_code == 200 and float(r.data['horas']) == 8, r.data
    assert encargado.post(f'{JORNADAS}{abierta}/aprobar/').status_code == 200
    assert encargado.post(JORNADAS, {'empleado': ana}, format='json').status_code == 405


def test_per_09_sin_permiso_403(per_01):
    """El operario ve sus jornadas pero no las corrige ni las aprueba (403)."""
    _, _, ana, _ = per_01
    jornada = _porteria(ana, 'entrada', 8)
    operario = _cliente_de(ana)
    assert operario.get(f'{JORNADAS}{jornada}/').status_code == 200
    assert operario.patch(f'{JORNADAS}{jornada}/', {'observacion': 'x'}, format='json').status_code == 403
    assert operario.post(f'{JORNADAS}{jornada}/aprobar/').status_code == 403


def test_per_10_cuadrilla_flujo_principal(per_01):
    """PER-10 de punta a punta: el encargado crea la cuadrilla con líder, agrega a Ana y a Beto por la ruta anidada y le
    asigna una tarea a la cuadrilla. Persona y cuadrilla a la vez no (422). El operario la ve pero no la arma (403)."""
    _, encargado, ana, beto = per_01
    r = encargado.post('/api/v1/personal/cuadrillas/', {'codigo': 'PRB-COS', 'nombre': 'Cosecha', 'lider': ana}, format='json')
    assert r.status_code == 201, r.data
    cuadrilla = r.data['id']
    miembros = f'/api/v1/personal/cuadrillas/{cuadrilla}/miembros/'
    for empleado in (ana, beto):
        r = encargado.post(miembros, {'cuadrilla': cuadrilla, 'empleado': empleado, 'desde': '2026-01-01'}, format='json')
        assert r.status_code == 201, r.data
    assert sorted(m['empleado'] for m in encargado.get(miembros).data['results']) == sorted([ana, beto])
    tarea = _sql("insert into personal.tarea (titulo, fecha) values ('Cosechar plátano', current_date + 3) returning id")[0]
    r = encargado.patch(f'/api/v1/personal/tareas/{tarea}/', {'cuadrilla': cuadrilla}, format='json')
    assert r.status_code == 200 and r.data['cuadrilla'] == cuadrilla, r.data
    assert encargado.patch(f'/api/v1/personal/tareas/{tarea}/', {'empleado': ana}, format='json').status_code == 422
    operario = _cliente_de(beto)
    assert operario.get(miembros).status_code == 200
    assert operario.post('/api/v1/personal/cuadrillas/', {'codigo': 'PRB-X', 'nombre': 'X'}, format='json').status_code == 403
    assert operario.post(miembros, {'cuadrilla': cuadrilla, 'empleado': beto, 'desde': '2026-02-01'}, format='json').status_code == 403
