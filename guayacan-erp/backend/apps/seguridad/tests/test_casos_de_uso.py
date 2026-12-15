"""Pruebas de aceptación de los casos de uso de seguridad.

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


@pytest.mark.skip(reason='SEG-01: por construir')
def test_seg_01_iniciar_sesion_doble_factor_flujo_principal():
    """SEG-01 · Iniciar sesión con doble factor"""


@pytest.mark.skip(reason='SEG-02: por construir')
def test_seg_02_inscribir_segundo_factor_recuperar_contrasena_flujo_principal():
    """SEG-02 · Inscribir el segundo factor y recuperar la contraseña"""


@pytest.mark.skip(reason='SEG-03: por construir')
def test_seg_03_detectar_bloquear_ataques_acceso_flujo_principal():
    """SEG-03 · Detectar y bloquear ataques de acceso"""


SEG = '/api/v1/seguridad/'


def _sql(consulta, *params):
    with connection.cursor() as cur:
        cur.execute(consulta, params)
        return cur.fetchone() if cur.description else None


@pytest.fixture
def admin(en_finca):
    """El administrador de la primera finca (tiene seguridad.atender_alerta) y su id."""
    usuario_id, predio_id = _sql('select u.id, f.predio_id from nucleo.usuario u cross join lateral nucleo.predios_del_usuario(u.id) f order by 2, 1 limit 1')
    en_finca(predio=predio_id, usuario=usuario_id)
    persona = _sql("insert into nucleo.usuario (nombre_completo, correo, contrasena_hash) values ('Prueba SEG', 'adm-seg04@prueba.local', 'x') "
                   'returning id')[0]
    _sql("insert into nucleo.usuario_rol (usuario_id, rol_id) select %s, id from nucleo.rol where codigo = 'administrador'", persona)
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {emitir_tokens(get_user_model().objects.get(pk=persona), predio_id)['acceso']}")
    return c, persona


def test_seg_04_atender_alerta_incidente_seguridad_flujo_principal(admin):
    """SEG-04 de punta a punta: el tablero muestra la alerta nueva; el administrador la toma (en análisis, a su nombre), no
    puede rebajarle la severidad (3a), abre un incidente con datos personales y lo enlaza. Sin reporte a la SIC no se cierra
    (4a), sin lecciones tampoco (5); con ambos queda cerrado y no se cierra otra vez."""
    cliente, yo = admin
    alerta = _sql("insert into seguridad.alerta_seguridad (tipo, severidad, fuente, detalle) values ('fuerza_bruta', 'alta', 'app', "
                  "'{\"ip\": \"190.0.0.9\"}') returning id")[0]
    tablero = cliente.get(SEG + 'tablero/').data
    assert alerta in [a['id'] for a in tablero['alertas_nuevas']] and 'bloqueos_activos' in tablero, tablero
    r = cliente.patch(f'{SEG}alertas-seguridad/{alerta}/', {'estado': 'en_analisis', 'severidad': 'baja'}, format='json')
    assert r.status_code == 200 and (r.data['estado'], r.data['severidad'], r.data['atendida_por']) == ('en_analisis', 'alta', yo), r.data
    r = cliente.post(SEG + 'incidentes/', {'titulo': 'Fuerza bruta contra el portal de clientes', 'severidad': 'alta', 'responsable': yo,
                                           'datos_personales_afectados': True}, format='json')
    assert r.status_code == 201, r.data
    incidente = r.data['id']
    assert cliente.patch(f'{SEG}alertas-seguridad/{alerta}/', {'incidente': incidente}, format='json').status_code == 200
    r = cliente.patch(f'{SEG}incidentes/{incidente}/', {'estado': 'cerrado', 'lecciones': 'Doble factor para clientes'}, format='json')
    assert r.status_code == 422 and 'SIC' in str(r.data), r.data
    r = cliente.patch(f'{SEG}incidentes/{incidente}/', {'estado': 'cerrado', 'reportado_sic_en': '2026-12-15'}, format='json')
    assert r.status_code == 422 and 'lecciones' in str(r.data), r.data
    r = cliente.patch(f'{SEG}incidentes/{incidente}/', {'estado': 'cerrado', 'reportado_sic_en': '2026-12-15',
                                                        'lecciones': 'Doble factor para clientes'}, format='json')
    assert r.status_code == 200 and r.data['cerrado_en'], r.data
    r = cliente.patch(f'{SEG}incidentes/{incidente}/', {'titulo': 'otro'}, format='json')
    assert r.status_code == 422 and 'ya est' in str(r.data), r.data


def test_seg_06_registrar_corrida_pruebas_flujo_principal(admin):
    """SEG-06 · El CI registra la corrida; con fallas queda una alerta (1a) y el tablero muestra la última por tipo. Una
    corrida no se cambia."""
    cliente, _ = admin
    r = cliente.post(SEG + 'ejecuciones-prueba/', {'tipo': 'integracion', 'suite': 'backend', 'version_sistema': '5.2.0', 'entorno': 'pruebas',
                                                   'total': 400, 'aprobadas': 398, 'fallidas': 2, 'herramienta': 'pytest'}, format='json')
    assert r.status_code == 201, r.data
    assert _sql("select severidad from seguridad.alerta_seguridad where detalle->>'ejecucion_id' = %s", str(r.data['id'])) == ('media',)
    ultima = {p['tipo']: p for p in cliente.get(SEG + 'tablero/').data['ultimas_pruebas']}
    assert ultima['integracion']['fallidas'] == 2
    assert cliente.patch(f"{SEG}ejecuciones-prueba/{r.data['id']}/", {'fallidas': 0}, format='json').status_code == 405


def test_seg_07_verificar_copias_seguridad_restauraciones_flujo_principal(admin):
    """SEG-07 · La copia sin cifrar la rechaza la base (1a); sin copia reciente revisar_copias alerta; la copia registrada
    aparece en el tablero. Por la API las copias solo se leen."""
    cliente, _ = admin
    with pytest.raises(IntegrityError), connection.cursor() as cur, transaction.atomic():
        cur.execute("insert into seguridad.copia_seguridad (alcance, destino, inicio, cifrada, exitosa) values ('postgresql', 'nube', now(), false, true)")
    _sql("insert into seguridad.copia_seguridad (alcance, destino, inicio, fin, cifrada, exitosa, restauracion_probada_en) "
         "values ('postgresql', 'nube', now() - interval '1 hour', now(), true, true, now())")
    assert _sql('select seguridad.revisar_copias()')[0] == 0
    assert cliente.get(SEG + 'tablero/').data['ultima_copia']['alcance'] == 'postgresql'
    assert cliente.post(SEG + 'copias-seguridad/', {}, format='json').status_code == 405


def _ingresar(correo):
    """Crea un operario con clave e inicia sesión por la API; devuelve el cuerpo de la respuesta."""
    usuario = get_user_model().objects.create_user(correo=correo, password='Clave-larga-2026', nombre_completo='Operario SEG')
    _sql("insert into nucleo.usuario_rol (usuario_id, rol_id) select %s, id from nucleo.rol where codigo = 'operario_granja'", usuario.pk)
    r = APIClient().post('/api/v1/auth/token/', {'correo': correo, 'contrasena': 'Clave-larga-2026'}, format='json')
    assert r.status_code == 200, r.data
    return usuario, r.data


def _con(acceso):
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f'Bearer {acceso}')
    return c


def test_seg_05_revocar_sesiones_levantar_bloqueos_flujo_principal(admin):
    """SEG-01 y SEG-05 de punta a punta: el operario inicia sesión y se le abre una sesión de 12 horas. El administrador la
    revoca con motivo (sin motivo, 422): su siguiente petición y el refresco responden 401. Revocada no se revoca otra vez.
    Al desactivar a una persona se cierran sus sesiones (NUC-02 4a)."""
    cliente, _ = admin
    _, datos = _ingresar('op-sesion@prueba.local')
    sid = _sql("select id from seguridad.sesion_usuario where usuario_id = (select id from nucleo.usuario where correo = 'op-sesion@prueba.local')")[0]
    assert _sql("select metodo, vence_en - iniciada_en from seguridad.sesion_usuario where id = %s", sid)[0] == 'contrasena'
    assert _con(datos['acceso']).get('/api/v1/nucleo/mis-fincas/').status_code == 200
    r = cliente.post(f'{SEG}sesiones/{sid}/revocar/', {}, format='json')
    assert r.status_code == 422 and 'motivo' in str(r.data), r.data
    assert cliente.post(f'{SEG}sesiones/{sid}/revocar/', {'motivo': 'Celular perdido'}, format='json').data == {'revocadas': 1}
    assert _con(datos['acceso']).get('/api/v1/nucleo/mis-fincas/').status_code == 401
    assert APIClient().post('/api/v1/auth/token/refrescar/', {'refresh': datos['refresco']}, format='json').status_code == 401
    r = cliente.post(f'{SEG}sesiones/{sid}/revocar/', {'motivo': 'otra vez'}, format='json')
    assert r.status_code == 422 and 'ya fue revocada' in str(r.data), r.data
    usuario, datos = _ingresar('op-retiro@prueba.local')
    assert _con(datos['acceso']).get('/api/v1/nucleo/mis-fincas/').status_code == 200
    _sql('update nucleo.usuario set activo = false where id = %s', usuario.pk)
    assert _con(datos['acceso']).get('/api/v1/nucleo/mis-fincas/').status_code == 401


def test_seg_05_levantar_bloqueo(admin):
    """SEG-05 paso 4: el bloqueo de una IP se levanta con motivo (sin motivo, 422), queda a nombre de quien lo levantó y no
    se levanta dos veces. El operario no revoca ni levanta (403)."""
    cliente, yo = admin
    bloqueo = _sql("insert into seguridad.bloqueo (tipo, ip, motivo) values ('ip', '190.0.0.77', 'Fuerza bruta') returning id")[0]
    assert _sql("select seguridad.ip_bloqueada('190.0.0.77')")[0] is True
    r = cliente.post(f'{SEG}bloqueos/{bloqueo}/levantar/', {}, format='json')
    assert r.status_code == 422 and 'motivo' in str(r.data), r.data
    r = cliente.post(f'{SEG}bloqueos/{bloqueo}/levantar/', {'motivo': 'Era la red de la oficina del contador'}, format='json')
    assert r.status_code == 200 and r.data['levantado_por'] == yo, r.data
    assert _sql("select seguridad.ip_bloqueada('190.0.0.77')")[0] is False
    r = cliente.post(f'{SEG}bloqueos/{bloqueo}/levantar/', {'motivo': 'x'}, format='json')
    assert r.status_code == 422 and 'ya fue levantado' in str(r.data), r.data
    _, datos = _ingresar('op-bloqueo@prueba.local')
    assert _con(datos['acceso']).post(f'{SEG}bloqueos/{bloqueo}/levantar/', {'motivo': 'x'}, format='json').status_code == 403
