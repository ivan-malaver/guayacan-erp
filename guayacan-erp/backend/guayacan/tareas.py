"""Tareas en segundo plano de Celery.

QUÉ ES CELERY
Un programa aparte («worker») que ejecuta tareas fuera de las peticiones web. «Celery Beat» es el reloj que
las lanza a la hora programada (la agenda está en config/celery.py). Redis es la cola donde se dejan las tareas.

IDEA PRINCIPAL
Las tareas de negocio no tienen lógica en Python: solo llaman funciones de PostgreSQL, que ya están probadas.
Python se encarga de recorrer las fincas y de fijar la sesión de cada una (igual que contexto.py en la web).
"""
import hashlib
import hmac
import json
import logging
import os
import urllib.error
import urllib.request

from celery import shared_task
from django.conf import settings
from django.db import connections, transaction

from guayacan.contexto import Contexto, fijar

log = logging.getLogger(__name__)
CONEXION = 'default'  # conexión con el usuario de la API (respeta la seguridad por filas)


def _fincas():
    """Ids de todas las fincas. nucleo.predio tiene seguridad por filas, por eso se leen con la conexión admin."""
    with connections['admin'].cursor() as cur:
        cur.execute('select id from nucleo.predio order by id')
        return [f[0] for f in cur.fetchall()]


def _con_contexto(predio_id, sql):
    """Ejecuta una sentencia SQL «como» la finca indicada, en su propia transacción."""
    with transaction.atomic(using=CONEXION), connections[CONEXION].cursor() as cur:
        # Sin usuario ni agente: es el sistema el que actúa. «Hoy» es el día de la finca, no el de UTC (ver contexto.fijar)
        cur.execute("select set_config('app.predio_id', %s, true), set_config('app.usuario_id', '', true), "
                    "set_config('app.agente_id', '', true), set_config('TimeZone', %s, true)",
                    [str(predio_id) if predio_id else '', settings.TIME_ZONE])
        cur.execute(sql)
        return cur.fetchall() if cur.description else None


@shared_task(name='guayacan.tareas.por_finca')
def por_finca(sql):
    """Corre una función de la base una vez por cada finca, con la seguridad por filas de esa finca.

    Ejemplo (config/celery.py): por_finca('select comercial.actualizar_mora()')
    """
    for predio in _fincas():
        try:
            _con_contexto(predio, sql)
        except Exception:  # noqa: BLE001  una finca con error no detiene a las demás
            log.exception('Tarea fallida en la finca %s: %s', predio, sql)


@shared_task(name='guayacan.tareas.facturar_pedidos')
def facturar_pedidos():
    """VTA-06: en cada finca factura los pedidos despachados sin factura y reenvía a la DIAN las pendientes.

    No es solo SQL porque el envío a la DIAN pasa por el proveedor tecnológico (guayacan/facturador.py).
    """
    from apps.comercial.services import facturar_pendientes  # aquí: las apps cargan después que este módulo

    for predio in _fincas():
        try:
            with transaction.atomic(using=CONEXION):
                fijar(Contexto(predio_id=predio))
                facturar_pendientes()
        except Exception:  # noqa: BLE001  una finca con error no detiene a las demás
            log.exception('Facturación fallida en la finca %s', predio)


@shared_task(name='guayacan.tareas.transmitir_nomina')
def transmitir_nomina():
    """NOM-08: en cada finca reenvía a la DIAN los documentos de nómina electrónica que quedaron pendientes."""
    from apps.nomina.services import transmitir_pendientes

    for predio in _fincas():
        try:
            with transaction.atomic(using=CONEXION):
                fijar(Contexto(predio_id=predio))
                transmitir_pendientes()
        except Exception:  # noqa: BLE001  una finca con error no detiene a las demás
            log.exception('Nómina electrónica fallida en la finca %s', predio)


@shared_task(name='guayacan.tareas.global_')
def global_(sql):
    """Funciones de mantenimiento que no dependen de una finca (crear particiones, revisar copias)."""
    with transaction.atomic(using='admin'), connections['admin'].cursor() as cur:
        cur.execute("select set_config('TimeZone', %s, true)", [settings.TIME_ZONE])
        cur.execute(sql)


@shared_task(name='guayacan.tareas.publicar_eventos')
def publicar_eventos(limite=200):
    """Entrega los eventos pendientes del outbox (nucleo.evento_salida) a Redis Streams.

    De ahí los leen MongoDB, el servicio de agentes y las integraciones. Corre cada 10 segundos.
    2a: si Redis no responde, los pendientes suman un intento y siguen pendientes; al quinto pasan a fallido y queda una
    alerta para el administrador. 4a: los consumidores son idempotentes por el id del evento.
    """
    import redis  # se importa aquí porque solo esta tarea lo usa (viene con celery[redis])

    r = redis.Redis.from_url(settings.CELERY_BROKER_URL)
    for predio in _fincas():
        try:
            _publicar_finca(r, predio, limite)
        except redis.RedisError:
            log.exception('Redis no recibió los eventos de la finca %s', predio)
            _contar_intento_fallido(predio, limite)


def _publicar_finca(r, predio, limite):
    """Una transacción por finca: bloquea los pendientes, los entrega y los marca; si Redis falla, nada cambia."""
    with transaction.atomic(using=CONEXION), connections[CONEXION].cursor() as cur:
        cur.execute("select set_config('app.predio_id', %s, true)", [str(predio)])
        # FOR UPDATE SKIP LOCKED: si otro worker ya tomó un evento, este lo salta (no se publica dos veces)
        cur.execute("select id, tipo_evento, entidad, entidad_id, carga from nucleo.evento_salida where estado = 'pendiente' "
                    "order by creado_en limit %s for update skip locked", [int(limite)])
        filas = cur.fetchall()
        for id_, tipo, entidad, entidad_id, carga in filas:
            # xadd agrega un mensaje al stream 'guayacan.eventos'
            r.xadd('guayacan.eventos', {'predio_id': predio, 'id': id_, 'tipo': tipo, 'entidad': entidad,
                                        'entidad_id': entidad_id, 'carga': json.dumps(carga)})
        if filas:
            cur.execute("update nucleo.evento_salida set estado = 'publicado', publicado_en = now(), intentos = intentos + 1 "
                        "where id = any(%s)", [[f[0] for f in filas]])


def _contar_intento_fallido(predio, limite):
    """NUC-09 2a: suma un intento a los pendientes; con 5 pasan a fallido y se alerta una vez por evento."""
    with transaction.atomic(using=CONEXION), connections[CONEXION].cursor() as cur:
        cur.execute("select set_config('app.predio_id', %s, true)", [str(predio)])
        cur.execute("update nucleo.evento_salida set intentos = intentos + 1, estado = case when intentos + 1 >= 5 then 'fallido' "
                    "else estado end where id in (select id from nucleo.evento_salida where estado = 'pendiente' order by creado_en "
                    "limit %s for update skip locked) returning id, estado", [int(limite)])
        fallidos = [id_ for id_, estado in cur.fetchall() if estado == 'fallido']
        if fallidos:
            cur.execute("insert into seguridad.alerta_seguridad (tipo, severidad, fuente, predio_id, detalle) "
                        "values ('otro', 'alta', 'monitoreo', %s, jsonb_build_object('motivo', 'eventos sin publicar tras 5 intentos', "
                        "'eventos', %s::bigint[]))", [predio, fallidos])


INTENTOS_WEBHOOK = 8  # NUC-10 4b: tras el octavo intento fallido la entrega queda fallida


def firmar_webhook(secreto, cuerpo):
    """Firma HMAC-SHA256 del cuerpo con el secreto del suscriptor; él la recalcula para saber que el evento es nuestro."""
    return 'sha256=' + hmac.new(secreto.encode(), cuerpo, hashlib.sha256).hexdigest()


def enviar_webhook(url, cuerpo, firma):
    """POST del evento al suscriptor; devuelve el código HTTP, o 0 si no respondió."""
    peticion = urllib.request.Request(url, data=cuerpo, method='POST',
                                      headers={'Content-Type': 'application/json', 'X-Guayacan-Firma': firma})
    try:
        with urllib.request.urlopen(peticion, timeout=10) as respuesta:  # noqa: S310 (solo https: lo exige la base)
            return respuesta.status
    except urllib.error.HTTPError as exc:
        return exc.code
    except (urllib.error.URLError, OSError):
        return 0


@shared_task(name='guayacan.tareas.entregar_webhooks')
def entregar_webhooks(limite=50):
    """NUC-10 4b · Entrega los eventos del outbox a los sistemas suscritos (webhooks), firmados y con reintentos.

    Corre cada 30 segundos. Cada evento nuevo crea una entrega por suscripción activa que lo pidió; si el suscriptor no
    responde 2xx se reintenta con espera creciente (1, 2, 4... minutos) y tras INTENTOS_WEBHOOK queda fallida y suma un
    fallo a la suscripción: con 10 seguidos nucleo.validar_webhook() la apaga. El secreto vive en el .env, en la variable
    que nombra secreto_ref.
    """
    for predio in _fincas():
        _entregar_webhooks_finca(predio, limite)


def _entregar_webhooks_finca(predio, limite):
    # shortcut: envía dentro de la transacción (bloquea cada entrega hasta 10 s); con muchos suscriptores, separar en dos pasos
    with transaction.atomic(using=CONEXION), connections[CONEXION].cursor() as cur:
        cur.execute("select set_config('app.predio_id', %s, true)", [str(predio)])
        cur.execute("insert into nucleo.webhook_entrega (suscripcion_id, evento_salida_id, proximo_intento) "
                    "select s.id, e.id, now() from nucleo.webhook_suscripcion s join nucleo.evento_salida e "
                    "on e.tipo_evento = any(s.eventos) and e.creado_en >= s.creado_en where s.activa "
                    "on conflict (predio_id, suscripcion_id, evento_salida_id) do nothing")
        cur.execute("select w.id, w.intentos, s.id, s.url, s.secreto_ref, e.id, e.tipo_evento, e.entidad, e.entidad_id, e.carga "
                    "from nucleo.webhook_entrega w join nucleo.webhook_suscripcion s on s.id = w.suscripcion_id "
                    "join nucleo.evento_salida e on e.id = w.evento_salida_id "
                    "where w.estado = 'pendiente' and s.activa and w.proximo_intento <= now() "
                    "order by w.proximo_intento limit %s for update of w skip locked", [int(limite)])
        for entrega, intentos, suscripcion, url, secreto_ref, evento, tipo, entidad, entidad_id, carga in cur.fetchall():
            cuerpo = json.dumps({'id': evento, 'tipo': tipo, 'entidad': entidad, 'entidad_id': entidad_id, 'carga': carga}).encode()
            secreto = os.environ.get(secreto_ref)
            if not secreto:
                log.warning('El webhook %s no tiene el secreto %s en el .env', suscripcion, secreto_ref)
            codigo = enviar_webhook(url, cuerpo, firmar_webhook(secreto, cuerpo)) if secreto else 0
            if 200 <= codigo < 300:
                cur.execute("update nucleo.webhook_entrega set estado = 'entregado', intentos = intentos + 1, codigo_respuesta = %s "
                            "where id = %s", [codigo, entrega])
                cur.execute('update nucleo.webhook_suscripcion set fallos_seguidos = 0 where id = %s and fallos_seguidos > 0', [suscripcion])
                continue
            fallida = intentos + 1 >= INTENTOS_WEBHOOK
            cur.execute("update nucleo.webhook_entrega set intentos = intentos + 1, codigo_respuesta = %s, "
                        "estado = case when %s then 'fallido' else estado end, "
                        "proximo_intento = now() + make_interval(mins => (2 ^ intentos)::int) where id = %s",
                        [codigo or None, fallida, entrega])
            if fallida:
                cur.execute('update nucleo.webhook_suscripcion set fallos_seguidos = fallos_seguidos + 1 where id = %s', [suscripcion])
