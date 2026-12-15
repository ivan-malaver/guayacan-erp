"""Pruebas de aceptación de los casos de uso de ia.

Cada función es la prueba del flujo principal de un caso de uso. Están marcadas con @pytest.mark.skip
(«saltar») porque el caso aún no está construido. Al construirlo:
1. Quite la línea @pytest.mark.skip.
2. Escriba la prueba del flujo principal y agregue una por cada flujo alterno de la especificación.
3. Corra pytest desde la carpeta backend (necesita la base cargada; ver INSTALAR.md)."""
import pytest
from django.contrib.auth import get_user_model
from django.db import connection, transaction
from rest_framework.test import APIClient

from guayacan.autenticacion import emitir_tokens


@pytest.mark.skip(reason='IA-03: por construir')
def test_ia_03_alimentar_base_conocimiento_flujo_principal():
    """IA-03 · Alimentar la base de conocimiento"""


@pytest.mark.skip(reason='IA-07: por construir')
def test_ia_07_pronosticar_demanda_flujo_principal():
    """IA-07 · Pronosticar la demanda"""


@pytest.mark.skip(reason='IA-08: por construir')
def test_ia_08_diagnosticar_foto_campo_flujo_principal():
    """IA-08 · Diagnosticar una foto de campo"""


@pytest.mark.skip(reason='IA-09: por construir')
def test_ia_09_simular_escenario_registrar_decision_flujo_principal():
    """IA-09 · Simular un escenario y registrar la decisión"""


BANDEJA = '/api/v1/ia/solicitudes-aprobacion/'


def _sql(consulta, *params):
    with connection.cursor() as cur:
        cur.execute(consulta, params)
        return cur.fetchone() if cur.description else None


@pytest.fixture
def ia(en_finca):
    """Un cliente de la API por rol (administrador y operario) en la primera finca."""
    usuario_id, predio_id = _sql('select u.id, f.predio_id from nucleo.usuario u cross join lateral nucleo.predios_del_usuario(u.id) f order by 2, 1 limit 1')
    en_finca(predio=predio_id, usuario=usuario_id)
    clientes = {}
    for rol in ('administrador', 'operario_granja'):
        persona = _sql("insert into nucleo.usuario (nombre_completo, correo, contrasena_hash) values ('Prueba IA', %s, 'x') returning id",
                       f'{rol}-ia@prueba.local')[0]
        _sql('insert into nucleo.usuario_rol (usuario_id, rol_id) select %s, id from nucleo.rol where codigo = %s', persona, rol)
        c = APIClient()
        c.credentials(HTTP_AUTHORIZATION=f"Bearer {emitir_tokens(get_user_model().objects.get(pk=persona), predio_id)['acceso']}")
        clientes[rol] = (c, persona)
    return clientes


def _solicitud(vence="now() + interval '1 day'"):
    """Lo que propone un agente: publicar una pieza en redes (no es una propuesta de precio)."""
    return _sql("insert into ia.solicitud_aprobacion (agente_id, herramienta_id, entidad, entidad_id, resumen, carga, vence_en) "
                "select (select min(id) from ia.agente), (select min(id) from ia.herramienta), 'redes.publicacion', 7, "
                f"'Publicar la oferta de huevos', '{{\"texto\": \"Huevos frescos\"}}', {vence} returning id")[0]


def test_ia_02_resolver_bandeja_aprobaciones_flujo_principal(ia):
    """IA-02 de punta a punta: el administrador ve la propuesta en la bandeja, corrige el texto y la aprueba; queda
    aprobada a su nombre y el evento lleva la carga editada al servicio de agentes. Otra se rechaza con motivo (sin
    motivo, 422) y el motivo le llega al agente. Lo resuelto no se resuelve otra vez (422)."""
    admin, admin_id = ia['administrador']
    uno, dos = _solicitud(), _solicitud()
    pendientes = [s['id'] for s in admin.get(BANDEJA, {'estado': 'pendiente', 'tamano': 500}).data['results']]
    assert {uno, dos} <= set(pendientes)
    r = admin.post(f'{BANDEJA}{uno}/aprobar/', {'carga': {'texto': 'Huevos frescos de campo'}}, format='json')
    assert r.status_code == 200 and (r.data['estado'], r.data['resuelto_por']) == ('aprobada', admin_id), r.data
    assert _sql("select carga->'carga'->>'texto' from nucleo.evento_salida where tipo_evento = 'ia.solicitud_aprobada' "
                'and entidad_id = %s', uno) == ('Huevos frescos de campo',)
    r = admin.post(f'{BANDEJA}{uno}/aprobar/', {}, format='json')
    assert r.status_code == 422 and 'ya est' in str(r.data), r.data
    r = admin.post(f'{BANDEJA}{dos}/rechazar/', {}, format='json')
    assert r.status_code == 422 and 'motivo' in str(r.data), r.data
    r = admin.post(f'{BANDEJA}{dos}/rechazar/', {'motivo': 'No publicamos precios sin el inventario del día'}, format='json')
    assert r.status_code == 200 and r.data['estado'] == 'rechazada', r.data
    assert _sql("select carga->>'motivo' from nucleo.evento_salida where tipo_evento = 'ia.solicitud_rechazada' and entidad_id = %s",
                dos) == ('No publicamos precios sin el inventario del día',)
    assert admin.patch(f'{BANDEJA}{dos}/', {'estado': 'pendiente'}, format='json').status_code == 405


def test_ia_02_vencida_y_agente_no_aprueba(ia):
    """3b: la vencida no se aprueba (422) y la tarea la marca vencida con aviso al agente. 3a: un agente no resuelve (la
    base lo frena aunque llegue por otro camino). El operario no tiene la bandeja (403)."""
    admin, _ = ia['administrador']
    vieja = _solicitud("now() - interval '1 hour'")
    r = admin.post(f'{BANDEJA}{vieja}/aprobar/', {}, format='json')
    assert r.status_code == 422 and 'venci' in str(r.data), r.data
    assert _sql('select ia.vencer_solicitudes()')[0] >= 1
    assert _sql('select estado from ia.solicitud_aprobacion where id = %s', vieja) == ('vencida',)
    assert _sql("select count(*) from nucleo.evento_salida where tipo_evento = 'ia.solicitud_vencida' and entidad_id = %s", vieja)[0] == 1
    otra = _solicitud()
    with pytest.raises(Exception, match='agente'), transaction.atomic():
        _sql("select set_config('app.agente_id', (select min(id) from ia.agente)::text, true)")
        _sql('select ia.resolver_solicitud(%s, true, null)', otra)
    operario, _ = ia['operario_granja']
    assert operario.post(f'{BANDEJA}{otra}/aprobar/', {}, format='json').status_code == 403


AGENTES = '/api/v1/ia/agentes/'


def test_ia_01_configurar_agente_herramientas_flujo_principal(ia):
    """IA-01 de punta a punta: el administrador baja el límite diario de un agente, le liga una herramienta de escritura
    (2a: advierte que irá a la bandeja), se la quita y pausa el agente. El catálogo de herramientas no se edita por la
    API y el operario no configura agentes (403)."""
    admin, _ = ia['administrador']
    agente = _sql('select min(id) from ia.agente')[0]
    r = admin.patch(f'{AGENTES}{agente}/', {'limite_costo_diario_usd': '2.50'}, format='json')
    assert r.status_code == 200 and r.data['limite_costo_diario_usd'] == '2.50', r.data
    escritura = _sql("select id from ia.herramienta h where (tipo = 'escritura' or requiere_aprobacion) and not exists "
                     "(select 1 from ia.agente_herramienta x where x.agente_id = %s and x.herramienta_id = h.id) order by id limit 1", agente)[0]
    r = admin.post(f'{AGENTES}{agente}/herramientas/', {'herramienta': escritura}, format='json')
    assert r.status_code == 201 and 'bandeja' in r.data['advertencia'], r.data
    assert admin.delete(f"{AGENTES}{agente}/herramientas/{r.data['id']}/").status_code == 204
    assert _sql('select count(*) from ia.agente_herramienta where agente_id = %s and herramienta_id = %s', agente, escritura)[0] == 0
    assert admin.patch(f'{AGENTES}{agente}/', {'activo': False}, format='json').data['activo'] is False
    assert admin.post('/api/v1/ia/herramientas/', {}, format='json').status_code == 405
    operario, _ = ia['operario_granja']
    assert operario.get(AGENTES).status_code == 200
    assert operario.patch(f'{AGENTES}{agente}/', {'activo': True}, format='json').status_code == 403
    assert operario.post(f'{AGENTES}{agente}/herramientas/', {'herramienta': escritura}, format='json').status_code == 403


def test_ia_06_controlar_consumo_costo_ia_flujo_principal(ia):
    """IA-06 de punta a punta: con un límite de 0.05 USD diarios, la primera llamada (0.03) deja al agente dentro del
    límite y la segunda lo saca (2a: el orquestador deja de llamar al modelo). Las dos se acumulan en una fila del día y
    del modelo, que el panel consulta por agente y fechas. El consumo no se escribe por la API (405)."""
    admin, _ = ia['administrador']
    agente = _sql('select min(id) from ia.agente')[0]
    _sql('update ia.agente set limite_costo_diario_usd = 0.05 where id = %s', agente)
    _sql("delete from ia.consumo_ia where agente_id = %s and fecha = current_date and modelo = 'prueba-ia06'", agente)
    _sql("select ia.registrar_consumo(%s, 'anthropic', 'prueba-ia06', 1000, 200, 0.03)", agente)
    assert _sql('select ia.dentro_del_limite(%s)', agente)[0] is True
    _sql("select ia.registrar_consumo(%s, 'anthropic', 'prueba-ia06', 500, 100, 0.03)", agente)
    assert _sql('select ia.dentro_del_limite(%s)', agente)[0] is False
    hoy = str(_sql('select current_date')[0])
    filas = [f for f in admin.get('/api/v1/ia/consumos/', {'agente': agente, 'desde': hoy, 'hasta': hoy}).data['results']
             if f['modelo'] == 'prueba-ia06']
    assert [(f['solicitudes'], f['tokens_entrada'], f['costo_usd']) for f in filas] == [(2, 1500, '0.0600')], filas
    assert admin.post('/api/v1/ia/consumos/', {}, format='json').status_code == 405


EVALUACIONES = '/api/v1/ia/evaluaciones-respuesta/'


def test_ia_05_evaluar_respuestas_agentes_flujo_principal(ia):
    """IA-05 de punta a punta: una persona sin permiso califica como cliente (aunque pida otro origen); el administrador
    revisa la semana del agente, anota la corrección y esta sale hacia la base de conocimiento. Fuera de 1 a 5, 422; una
    calificación no se edita (405)."""
    admin, _ = ia['administrador']
    operario, _ = ia['operario_granja']
    agente = _sql('select min(id) from ia.agente')[0]
    r = operario.post(EVALUACIONES, {'agente': agente, 'mensaje_ref': '6750a1b2c3d4e5f601234567', 'calificacion': 2,
                                     'motivo': 'incompleta', 'origen': 'administrador'}, format='json')
    assert r.status_code == 201 and r.data['origen'] == 'cliente', r.data
    r = admin.post(EVALUACIONES, {'agente': agente, 'mensaje_ref': '6750a1b2c3d4e5f601234567', 'calificacion': 3, 'motivo': 'incompleta',
                                  'comentario': 'Faltó decir que el despacho a Pasto es los martes'}, format='json')
    assert r.status_code == 201 and r.data['origen'] == 'administrador', r.data
    assert _sql("select carga->>'comentario' from nucleo.evento_salida where tipo_evento = 'ia.respuesta_corregida' and entidad_id = %s",
                r.data['id']) == ('Faltó decir que el despacho a Pasto es los martes',)
    hoy = str(_sql('select current_date')[0])
    semana = admin.get(EVALUACIONES, {'agente': agente, 'origen': 'cliente', 'desde': hoy, 'hasta': hoy}).data['results']
    assert semana and all(e['origen'] == 'cliente' for e in semana), semana
    r = admin.post(EVALUACIONES, {'agente': agente, 'mensaje_ref': '6750a1b2c3d4e5f601234567', 'calificacion': 6}, format='json')
    assert r.status_code == 422, r.data
    assert admin.patch(f"{EVALUACIONES}{semana[0]['id']}/", {'calificacion': 5}, format='json').status_code == 405


RECOMENDACIONES = '/api/v1/ia/recomendaciones/'


def _recomendacion(admin, titulo='Vacunar contra Newcastle antes de la ola de frío'):
    r = admin.post(RECOMENDACIONES, {'agente': _sql('select min(id) from ia.agente')[0], 'tipo': 'produccion', 'titulo': titulo,
                                     'descripcion': 'La mortalidad subió 3 semanas seguidas', 'evidencia': {'mortalidad_pct': [1.2, 1.8, 2.4]},
                                     'prioridad': 'alta', 'fecha_limite': '2026-12-20'}, format='json')
    assert r.status_code == 201 and r.data['estado'] == 'nueva', r.data
    return r.data['id']


def test_ia_04_recibir_seguir_recomendaciones_flujo_principal(ia):
    """IA-04 de punta a punta: el administrador acepta la recomendación y se vuelve una tarea con su plazo y prioridad;
    al cerrarla anota si dio resultado. Otra se descarta con motivo (sin motivo, 422) y el motivo llega al agente. Lo
    decidido no se decide otra vez (422) y el operario no decide (403)."""
    admin, admin_id = ia['administrador']
    aceptada = _recomendacion(admin)
    r = admin.post(f'{RECOMENDACIONES}{aceptada}/decidir/', {'decision': 'aceptar'}, format='json')
    assert r.status_code == 200 and (r.data['estado'], r.data['decidida_por']) == ('aceptada', admin_id) and r.data['tarea'], r.data
    assert _sql('select fecha::text, prioridad, origen from personal.tarea where id = %s', r.data['tarea']) == ('2026-12-20', 'alta', 'agente')
    r = admin.post(f'{RECOMENDACIONES}{aceptada}/decidir/', {'decision': 'descartar', 'motivo': 'x'}, format='json')
    assert r.status_code == 422 and 'ya est' in str(r.data), r.data
    r = admin.post(f'{RECOMENDACIONES}{aceptada}/cerrar/', {}, format='json')
    assert r.status_code == 422 and 'resultado' in str(r.data), r.data
    r = admin.post(f'{RECOMENDACIONES}{aceptada}/cerrar/', {'resultado': 'La mortalidad bajó a 0,9 %'}, format='json')
    assert r.status_code == 200 and r.data['estado'] == 'cumplida', r.data
    descartada = _recomendacion(admin, 'Bajar el precio del huevo AA')
    r = admin.post(f'{RECOMENDACIONES}{descartada}/decidir/', {'decision': 'descartar'}, format='json')
    assert r.status_code == 422 and 'motivo' in str(r.data), r.data
    r = admin.post(f'{RECOMENDACIONES}{descartada}/decidir/', {'decision': 'descartar', 'motivo': 'Ya hay contrato con el hotel'},
                   format='json')
    assert r.status_code == 200 and r.data['estado'] == 'descartada', r.data
    assert _sql("select carga->>'motivo' from nucleo.evento_salida where tipo_evento = 'ia.recomendacion_descartada' and entidad_id = %s",
                descartada) == ('Ya hay contrato con el hotel',)
    operario, _ = ia['operario_granja']
    otra = _recomendacion(admin, 'Otra')
    assert operario.post(f'{RECOMENDACIONES}{otra}/decidir/', {'decision': 'aceptar'}, format='json').status_code == 403
    assert admin.patch(f'{RECOMENDACIONES}{otra}/', {'estado': 'aceptada'}, format='json').status_code == 405
