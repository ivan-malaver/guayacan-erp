"""Casos de uso del esquema personal: una función por caso de uso.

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
from django.db import connection, transaction
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import PermissionDenied

from guayacan.db import consultar
from guayacan.eventos import publicar
from guayacan.permisos import tiene_permiso

from . import models


def per_03_generar_tareas_dia(*, fecha=None):
    """PER-03 · Generar las tareas del día

    Actores: Tareas programadas; secundarios: Coordinador (IA)
    Fase 1
    Tablas: personal.tarea, personal.paso_tarea
    Reglas en la base: personal.generar_tareas_del_dia()
    Endpoints: POST /api/v1/personal/tareas/generar-dia/
    Requerimientos: RQ-28

    Parámetros: fecha (por omisión hoy). Devuelve cuántas tareas creó.
    La corre cada día la tarea 'tareas-del-dia' (config/celery.py, 4:30); el endpoint la dispara a mano. La base crea las
    tareas pendientes y sin asignar con sus pasos, y generar dos veces el mismo día no duplica. 2a: si un agente intenta
    asignar, personal.validar_tarea() lo rechaza.
    """
    with transaction.atomic(), connection.cursor() as cur:
        cur.execute('select personal.generar_tareas_del_dia(coalesce(%s, current_date))', [fecha])
        return cur.fetchone()[0]


def per_04_asignar_tarea(*, usuario, tarea, **datos):
    """PER-04 · Asignar una tarea

    Actores: Encargado de finca; secundarios: Coordinador (IA)
    Fase 1
    Tablas: personal.tarea
    Reglas en la base: personal.validar_tarea(), personal.validar_area_tarea(), personal.empleado_disponible(), formacion.esta_habilitado()
    Endpoints: CRUD de sus tablas
    Requerimientos: RQ-28, RQ-30

    Parámetros: usuario (el encargado), tarea (la que se asigna) y **datos (lo que validó TareaSerializer en el PATCH:
    empleado o cuadrilla y, si cambian, fecha u otros campos).
    La base valida todo al guardar: un agente no asigna; el trabajador (o cada miembro de la cuadrilla) debe estar
    disponible (3b), habilitado si la plantilla exige un curso (3a) y ser del área (3c); persona y cuadrilla a la vez no (2a).
    Devuelve la tarea asignada.
    """
    with transaction.atomic():
        for campo, valor in datos.items():
            setattr(tarea, campo, valor)
        tarea.save()
        # Paso 3: aviso para la app del trabajador
        publicar('personal.tarea_asignada', 'personal.tarea', tarea.id,
                 {'titulo': tarea.titulo, 'fecha': tarea.fecha, 'empleado_id': tarea.empleado_id, 'cuadrilla_id': tarea.cuadrilla_id})
    return tarea


def per_04_candidatos(*, tarea_id):
    """PER-04 paso 1: trabajadores que la base dejaría asignar a la tarea, con los que tienen turno ese día primero.

    Usa las mismas funciones que valida la base al guardar: disponible, del área (si la tarea tiene) y habilitado (si la
    plantilla exige un curso). Devuelve una lista de {'empleado', 'nombre', 'cargo', 'con_turno'}.
    """
    with connection.cursor() as cur:
        cur.execute("select e.id, concat_ws(' ', te.nombres, te.apellidos), e.cargo, "
                    "exists (select 1 from personal.turno u where u.empleado_id = e.id and u.fecha = t.fecha and u.tipo <> 'descanso') "
                    "from personal.tarea t left join personal.plantilla_tarea p on p.id = t.plantilla_tarea_id "
                    "cross join terceros.empleado e join terceros.tercero te on te.id = e.tercero_id "
                    "where t.id = %s and personal.empleado_disponible(e.id, t.fecha) "
                    "and (t.area_id is null or personal.es_miembro_area(e.id, t.area_id, t.fecha)) "
                    "and (p.competencia_id is null or formacion.esta_habilitado(e.tercero_id, p.competencia_id, t.fecha)) "
                    "order by 4 desc, 2", [tarea_id])
        return [dict(zip(('empleado', 'nombre', 'cargo', 'con_turno'), fila, strict=True)) for fila in cur.fetchall()]


def per_05_ejecutar_tarea_evidencia(*, usuario, tarea, **datos):
    """PER-05 · Ejecutar una tarea con evidencia

    Actores: Operario de campo
    Fase 1
    Tablas: personal.tarea, personal.paso_tarea, personal.evidencia_tarea
    Reglas en la base: personal.validar_tarea()
    Endpoints: CRUD de sus tablas
    Requerimientos: RQ-28, RNF-03

    Parámetros: usuario (el trabajador), tarea y **datos (lo que validó TareaSerializer: estado en_curso o terminada,
    cantidad...). Devuelve la tarea.

    Todas las reglas están en la base porque la sincronización sin conexión (NUC-05) no pasa por aquí:
    - quién: solo el trabajador asignado, su cuadrilla o quien tiene personal.asignar_tarea (403 si no);
    - horas de inicio y fin, y el aviso personal.tarea_terminada al aprobador (personal.validar_tarea);
    - pasos solo en una tarea en curso (personal.validar_paso_tarea) y evidencias solo en curso o terminada
      (personal.validar_evidencia_tarea). Pasos y evidencias se guardan con su CRUD anidado.
    """
    with transaction.atomic():
        for campo, valor in datos.items():
            setattr(tarea, campo, valor)
        tarea.save()
        tarea.refresh_from_db()  # las horas de inicio y fin las puso el disparador de la base
    return tarea


def per_06_aprobar_devolver_tarea(*, usuario, tarea_id, decision, motivo=None):
    """PER-06 · Aprobar o devolver una tarea

    Actores: Encargado de finca
    Fase 1
    Tablas: personal.tarea
    Reglas en la base: personal.validar_tarea(), personal.es_responsable_area()
    Endpoints: POST /api/v1/personal/tareas/{id}/aprobar/; POST /api/v1/personal/tareas/{id}/devolver/
    Requerimientos: RQ-28, RQ-29

    Parámetros: usuario (el aprobador), tarea_id, decision ('aprobar' o 'devolver') y motivo (obligatorio al devolver;
    al aprobar es un comentario opcional).
    La base (personal.validar_tarea) exige: tarea terminada (422); una persona; permiso personal.aprobar_tarea o ser
    responsable del área (403); nunca la propia tarea, ni de su cuadrilla (403); devolver con motivo; y pone quién y cuándo.
    Devuelve la tarea aprobada (inmutable, entra a la prenómina) o devuelta (el trabajador la retoma en curso).
    """
    tarea = models.Tarea.objects.select_for_update().get(pk=tarea_id)
    with transaction.atomic():
        tarea.estado = 'aprobada' if decision == 'aprobar' else 'devuelta'
        tarea.comentario_revision = motivo
        tarea.save(update_fields=['estado', 'comentario_revision'])
        tarea.refresh_from_db()  # aprobado_por y aprobado_en los pone la base
        # Aviso para la app del trabajador
        publicar(f'personal.tarea_{tarea.estado}', 'personal.tarea', tarea.id,
                 {'titulo': tarea.titulo, 'empleado_id': tarea.empleado_id, 'cuadrilla_id': tarea.cuadrilla_id,
                  'motivo': motivo, 'aprobado_por': tarea.aprobado_por_id})
    return tarea


def per_07_generar_turnos(*, cronograma_id):
    """PER-07 paso 3 · Generar los turnos del cronograma desde los patrones asignados

    Actores: Encargado de finca; secundarios: Coordinador (IA)
    Fase 2
    Tablas: personal.cronograma, personal.patron_turno, personal.asignacion_patron, personal.requerimiento_cobertura, personal.turno
    Reglas en la base: personal.generar_turnos(), personal.huecos_cobertura(), personal.publicar_cronograma(), personal.validar_turno()
    Endpoints: POST /api/v1/personal/cronogramas/{id}/generar/; GET /api/v1/personal/cronogramas/{id}/huecos/; POST /api/v1/personal/cronogramas/{id}/publicar/
    Requerimientos: RQ-40

    Devuelve cuántos turnos creó. Solo en borrador (422); salta los días de ausencia y no repite turnos ya creados.
    Cada turno pasa por personal.validar_turno(): 3a el de noche suma al día en que empieza; 4a cruces o menos de 10 h
    de descanso: 422. Los ajustes a mano van por el CRUD de turnos.
    """
    get_object_or_404(models.Cronograma, pk=cronograma_id)
    with transaction.atomic(), connection.cursor() as cur:
        cur.execute('select personal.generar_turnos(%s)', [cronograma_id])
        return cur.fetchone()[0]


def per_07_huecos(*, cronograma_id):
    """PER-07 paso 4 · Horas del cronograma con menos personas que las requeridas por el área."""
    get_object_or_404(models.Cronograma, pk=cronograma_id)
    return consultar('select fecha, hora, requeridas, programadas from personal.huecos_cobertura(%s)', [cronograma_id])


def per_07_publicar_cronograma(*, cronograma_id, permitir_huecos=None):
    """PER-07 paso 5 · Publicar el cronograma; los trabajadores ven sus turnos.

    personal.publicar_cronograma() exige una persona y rechaza (422, con el detalle) 5a más de 42 + 12 horas en una
    semana, siete días sin descanso o huecos de cobertura. 5b con permitir_huecos se publica igual y los huecos vuelven
    en la respuesta como advertencia. Publicar otra vez no cambia nada; uno cerrado lo rechaza la base (422).
    Devuelve (cronograma, huecos).
    """
    with transaction.atomic():
        cronograma = get_object_or_404(models.Cronograma.objects.select_for_update(), pk=cronograma_id)
        if cronograma.estado == 'publicado':
            return cronograma, per_07_huecos(cronograma_id=cronograma_id)
        if permitir_huecos is not None:
            cronograma.permitir_huecos = permitir_huecos
        cronograma.estado = 'publicado'
        cronograma.save(update_fields=['permitir_huecos', 'estado'])
        cronograma.refresh_from_db()
        huecos = per_07_huecos(cronograma_id=cronograma_id)
        publicar('personal.cronograma_publicado', 'personal.cronograma', cronograma.id,
                 {'area_id': cronograma.area_id, 'desde': str(cronograma.desde), 'hasta': str(cronograma.hasta), 'huecos': len(huecos)})
    return cronograma, huecos


def per_07_cerrar_cronograma(*, cronograma_id):
    """PER-07 · Cerrar el cronograma cuando termina su periodo: queda de solo lectura. La base solo cierra uno publicado
    (422) y después no deja cambiarlo."""
    with transaction.atomic():
        cronograma = get_object_or_404(models.Cronograma.objects.select_for_update(), pk=cronograma_id)
        cronograma.estado = 'cerrado'
        cronograma.save(update_fields=['estado'])
    return cronograma


def per_08_guardar_ausencia(*, usuario, serializer):
    """PER-08 paso 2 · El encargado registra la ausencia (tipo, fechas, soporte; nunca el diagnóstico)

    Actores: Operario de campo, Encargado de finca
    Fase 2
    Tablas: personal.disponibilidad, personal.ausencia
    Reglas en la base: personal.empleado_disponible()
    Endpoints: CRUD de sus tablas
    Requerimientos: RQ-40

    Parámetros: usuario (el encargado, con personal.registrar_ausencia) y serializer (AusenciaSerializer validado).
    Quien la registra la aprueba. Desde ahí la base no deja programar turnos ni asignar tareas esos días. 2a: los turnos
    ya programados quedan y se avisa con personal.ausencia_con_turnos para que el encargado reasigne (decisión del usuario).
    """
    with transaction.atomic():
        if serializer.instance is None:
            serializer.save(aprobada_por=usuario)
        else:
            serializer.save()
        ausencia = serializer.instance
        turnos = consultar("select id, fecha, cronograma_id from personal.turno where empleado_id = %s and fecha between %s and %s "
                           "and tipo <> 'descanso' order by fecha", [ausencia.empleado_id, ausencia.desde, ausencia.hasta])
        if turnos:
            publicar('personal.ausencia_con_turnos', 'personal.ausencia', ausencia.id,
                     {'empleado_id': ausencia.empleado_id, 'turnos': [{**t, 'fecha': str(t['fecha'])} for t in turnos]})
    return ausencia


def per_08_guardar_disponibilidad(*, usuario, serializer):
    """PER-08 paso 1 · El trabajador marca sus días y horas (disponible, preferido o no disponible).

    Cada uno escribe la suya; quien asigna tareas (personal.asignar_tarea) la de cualquiera. Lo demás: 403.
    """
    empleado = serializer.validated_data.get('empleado') or serializer.instance.empleado
    propio = consultar('select 1 from terceros.empleado where id = %s and tercero_id = nucleo.tercero_de_usuario(%s)',
                       [empleado.pk, usuario.pk])
    if not propio and not tiene_permiso(usuario.pk, 'personal.asignar_tarea'):
        raise PermissionDenied('Cada trabajador registra su propia disponibilidad')
    serializer.save()
    return serializer.instance


def per_09_aprobar_jornada(*, usuario, jornada_id):
    """PER-09 paso 3 · El encargado aprueba la jornada; la prenómina (NOM-02) solo toma las aprobadas.

    Actores: Operario de campo; secundarios: Portería
    Fase 1
    Tablas: personal.jornada, personal.credencial_trabajo
    Reglas en la base: personal.calcular_jornada()
    Endpoints: CRUD de sus tablas; POST /api/v1/personal/jornadas/{id}/aprobar/
    Requerimientos: RQ-28, RQ-29

    Pasos 1 y 2 no pasan por aquí: el carné en portería o en la tableta del área (AGD-04, agenda.registro_acceso) abre y
    cierra la jornada y la base calcula las horas. 2a: la salida olvidada se corrige con PATCH y observación (la base
    la exige). personal.calcular_jornada() rechaza (422) aprobar una jornada abierta o ya aprobada y exige una persona.
    """
    with transaction.atomic():
        jornada = get_object_or_404(models.Jornada.objects.select_for_update(), pk=jornada_id)
        jornada.aprobada_por = usuario
        jornada.save(update_fields=['aprobada_por'])
        jornada.refresh_from_db()
    return jornada


def per_10_organizar_cuadrillas(*, usuario, **datos):
    """PER-10 · Organizar cuadrillas

    Actores: Encargado de finca
    Fase 1
    Tablas: personal.cuadrilla, personal.cuadrilla_miembro
    Reglas en la base: formato y permisos de DRF
    Endpoints: CRUD de sus tablas
    Requerimientos: RQ-28

    Parámetros: usuario (quien hace la petición) y **datos (lo que validó el serializer).
    """
    # Por construir. Pasos sugeridos para PER-10:
    # 1. with transaction.atomic():
    # 3. Guardar con el serializer (el CRUD ya lo hace) o con models.<Clase>.objects.create(...)
    # 4. publicar('personal.<hecho>', '<esquema.tabla>', id, {...}) si otros módulos deben enterarse
    # 5. Devolver el resultado para la respuesta
    raise NotImplementedError('PER-10: por construir')
