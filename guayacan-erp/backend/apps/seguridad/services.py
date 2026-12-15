"""Casos de uso del esquema seguridad: una función por caso de uso.

POR QUÉ UNA CAPA DE SERVICIOS
Las vistas solo reciben y responden. La operación de negocio vive aquí para poder llamarla desde la API,
desde una tarea programada (Celery) o desde una prueba, siempre de la misma manera.

PATRÓN PARA CONSTRUIR CADA FUNCIÓN (ejemplo completo en docs/desarrollo/02_construir_un_caso_de_uso.md)
1. with transaction.atomic():  todo o nada; si algo falla no queda nada a medias.
2. Llamar la función de PostgreSQL que aplica la regla (están listadas en «Reglas en la base»).
   No repita la regla en Python: la base ya la valida y está probada.
3. Si la base rechaza, lanza un error con el mensaje en español; guayacan/errores.py lo convierte en
   una respuesta 422 o 409 para el usuario. No hace falta capturarlo aquí.
4. publicar(...) un evento si otros módulos o los agentes deben enterarse (patrón outbox).
5. Devolver el objeto o los datos que mostrará la respuesta.

Cada función está vacía (NotImplementedError) y su documentación resume la especificación.
Especificación completa: documento técnico (pestaña de casos de uso) y docs/casos-de-uso/."""
# transaction y publicar aún no se usan (las funciones están vacías); «noqa» evita el aviso del revisor
from django.db import connection, transaction  # noqa: F401
from django.shortcuts import get_object_or_404

from guayacan.db import consultar
from guayacan.eventos import publicar  # noqa: F401

from . import models


def seg_01_iniciar_sesion_doble_factor(*, usuario, **datos):
    """SEG-01 · Iniciar sesión con doble factor

    Actores: Usuario autenticado
    Fase 1
    Tablas: seguridad.intento_acceso, seguridad.sesion_usuario, seguridad.factor_autenticacion
    Reglas en la base: seguridad.registrar_intento(), seguridad.requiere_doble_factor(), seguridad.validar_sesion()
    Endpoints: POST /api/v1/auth/token/; POST /api/v1/auth/doble-factor/verificar/
    Requerimientos: RF-01, RF-03, RQ-35

    Parámetros: usuario (quien hace la petición) y **datos (lo que validó el serializer).
    """
    # Por construir. Pasos sugeridos para SEG-01:
    # 1. with transaction.atomic():
    # 3. Llamar a la base: seguridad.registrar_intento(), seguridad.requiere_doble_factor(), seguridad.validar_sesion()
    # 4. publicar('seguridad.<hecho>', '<esquema.tabla>', id, {...}) si otros módulos deben enterarse
    # 5. Devolver el resultado para la respuesta
    raise NotImplementedError('SEG-01: por construir')


def seg_02_inscribir_segundo_factor_recuperar_contrasena(*, usuario, **datos):
    """SEG-02 · Inscribir el segundo factor y recuperar la contraseña

    Actores: Usuario autenticado; secundarios: Correo y SMS
    Fase 1
    Tablas: seguridad.factor_autenticacion
    Reglas en la base: formato y permisos de DRF
    Endpoints: POST /api/v1/auth/doble-factor/inscribir/; POST /api/v1/auth/recuperar/
    Requerimientos: RF-03, RQ-35

    Parámetros: usuario (quien hace la petición) y **datos (lo que validó el serializer).
    """
    # Por construir. Pasos sugeridos para SEG-02:
    # 1. with transaction.atomic():
    # 3. Guardar con el serializer (el CRUD ya lo hace) o con models.<Clase>.objects.create(...)
    # 4. publicar('seguridad.<hecho>', '<esquema.tabla>', id, {...}) si otros módulos deben enterarse
    # 5. Devolver el resultado para la respuesta
    raise NotImplementedError('SEG-02: por construir')


def seg_03_detectar_bloquear_ataques_acceso(*, usuario, **datos):
    """SEG-03 · Detectar y bloquear ataques de acceso

    Actores: Tareas programadas; secundarios: Vigía de seguridad (IA)
    Fase 1
    Tablas: seguridad.regla_deteccion, seguridad.bloqueo, seguridad.senuelo, seguridad.alerta_seguridad
    Reglas en la base: seguridad.registrar_intento(), seguridad.vigilar_exportaciones(), seguridad.ip_bloqueada(), seguridad.cuenta_bloqueada()
    Endpoints: CRUD de sus tablas
    Requerimientos: RQ-35

    Parámetros: usuario (quien hace la petición) y **datos (lo que validó el serializer).
    """
    # Por construir. Pasos sugeridos para SEG-03:
    # 1. with transaction.atomic():
    # 3. Llamar a la base: seguridad.registrar_intento(), seguridad.vigilar_exportaciones(), seguridad.ip_bloqueada()
    # 4. publicar('seguridad.<hecho>', '<esquema.tabla>', id, {...}) si otros módulos deben enterarse
    # 5. Devolver el resultado para la respuesta
    raise NotImplementedError('SEG-03: por construir')


def seg_05_revocar(*, sesion_id, motivo, todas=False):
    """SEG-05 paso 2 · Revoca la sesión, o todas las abiertas de su usuario (seguridad.revocar_sesiones()).

    seguridad.proteger_sesion(): exige motivo (422), una revocada no se revoca otra vez y no se borra. El siguiente uso
    del token responde 401 (guayacan.autenticacion.JWTConSesion). Devuelve cuántas se cerraron.
    """
    with transaction.atomic():
        sesion = get_object_or_404(models.SesionUsuario.objects.select_for_update(), pk=sesion_id)
        with connection.cursor() as cur:
            if todas:
                cur.execute('select seguridad.revocar_sesiones(%s, %s)', [sesion.usuario_id, motivo])
                return cur.fetchone()[0]
            cur.execute('update seguridad.sesion_usuario set revocada_en = now(), motivo_revocacion = %s where id = %s', [motivo, sesion.id])
            return cur.rowcount


def seg_05_levantar_bloqueo(*, usuario, bloqueo_id, motivo):
    """SEG-05 paso 4 · Levanta el bloqueo de una cuenta o una IP con motivo (seguridad.proteger_bloqueo(): una vez, por una
    persona). 4a: el que vence solo no hace falta levantarlo y queda en el historial."""
    with transaction.atomic():
        bloqueo = get_object_or_404(models.Bloqueo.objects.select_for_update(), pk=bloqueo_id)
        with connection.cursor() as cur:
            cur.execute('update seguridad.bloqueo set levantado_por = %s, motivo_levantamiento = %s where id = %s',
                        [usuario.pk, motivo, bloqueo.id])
        bloqueo.refresh_from_db()
    return bloqueo


def seg_04_tablero():
    """SEG-04 paso 1 · Lo que el administrador revisa primero. Atender es el CRUD: PATCH /alertas-seguridad/{id}/ {estado,
    incidente} (seguridad.proteger_alerta(): solo su atención; 3a la severidad no cambia) y /incidentes/
    (seguridad.proteger_incidente(): persona, lecciones y, con datos personales, reporte a la SIC antes de cerrar, 4a).
    SEG-06: la corrida con fallas alerta (seguridad.avisar_prueba_fallida()); SEG-07: seguridad.revisar_copias() cada noche.
    """
    return {
        'alertas_24h': consultar("select severidad, estado, count(*) as cantidad from seguridad.alerta_seguridad "
                                 "where ocurrido_en > now() - interval '24 hours' group by 1, 2 order by 1, 2"),
        'alertas_nuevas': consultar("select id, tipo, severidad, ocurrido_en, detalle from seguridad.alerta_seguridad "
                                    "where estado = 'nueva' order by ocurrido_en desc limit 50"),
        'bloqueos_activos': consultar('select id, tipo, usuario_id, host(ip) as ip, motivo, desde, hasta from seguridad.bloqueo '
                                      'where levantado_por is null and (hasta is null or hasta > now()) order by desde desc'),
        'accesos_fallidos_24h': consultar("select count(*) as cantidad from seguridad.intento_acceso "
                                          "where not exito and ocurrido_en > now() - interval '24 hours'")[0]['cantidad'],
        'ultima_copia': (consultar('select alcance, destino, fin, restauracion_probada_en from seguridad.copia_seguridad '
                                   'where exitosa order by fin desc nulls last limit 1') or [None])[0],
        'ultimas_pruebas': consultar('select distinct on (tipo) tipo, suite, version_sistema, entorno, total, aprobadas, fallidas, '
                                     'ejecutada_en from seguridad.ejecucion_prueba order by tipo, ejecutada_en desc'),
    }
