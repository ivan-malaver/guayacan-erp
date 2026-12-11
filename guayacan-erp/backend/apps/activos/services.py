"""Casos de uso del esquema activos: una función por caso de uso.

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
from django.db.models import Max

from guayacan.eventos import publicar

from . import models


def act_03_generar_cerrar_ordenes_mantenimiento(*, usuario, fecha=None):
    """ACT-03 · Generar y cerrar órdenes de mantenimiento

    Actores: Tareas programadas, Encargado de finca, Operario de campo
    Fase 1
    Tablas: activos.orden_trabajo, activos.repuesto_orden, personal.tarea
    Reglas en la base: activos.generar_ordenes_trabajo() (pasos 1-2, 1a no duplica la abierta; tarea diaria
    'ordenes-mantenimiento'), activos.preparar_orden_trabajo() (la orden hecha a mano también llega como tarea),
    activos.salida_repuesto() (3a kardex y costo), activos.cerrar_orden() (paso 4 reinicia el plan); migración 043
    Endpoints: POST /api/v1/activos/ordenes-trabajo/generar/ {fecha}; CRUD /ordenes-trabajo/ y /ordenes-trabajo/{id}/repuestos/;
    POST /ordenes-trabajo/{id}/cerrar/ {lectura_cierre, costo_mano_obra}
    Requerimientos: RF-15

    Pasos 1 y 2 a pedido (lo mismo que hace la tarea de la noche). Devuelve las órdenes creadas.
    """
    with transaction.atomic(), connection.cursor() as cur:
        antes = models.OrdenTrabajo.objects.aggregate(m=Max('id'))['m'] or 0
        cur.execute('select activos.generar_ordenes_trabajo(coalesce(%s, current_date))', [fecha])
        return list(models.OrdenTrabajo.objects.filter(id__gt=antes).order_by('id'))


def cerrar_orden_trabajo(*, orden, **datos):
    """ACT-03 paso 4: cierra la orden (la base reinicia el plan desde la lectura) y publica activos.orden_cerrada con su
    costo para la contabilidad. Devuelve la orden."""
    with transaction.atomic():
        for campo, valor in datos.items():
            setattr(orden, campo, valor)
        orden.estado = 'cerrada'
        orden.save(update_fields=['estado', *datos])
        orden.refresh_from_db()
        publicar('activos.orden_cerrada', 'activos.orden_trabajo', orden.id,
                 {'activo_id': orden.activo_id, 'tipo': orden.tipo, 'costo_repuestos': str(orden.costo_repuestos),
                  'costo_mano_obra': str(orden.costo_mano_obra)})
    return orden


def act_04_depreciar_activos_mes(*, usuario, mes):
    """ACT-04 · Depreciar los activos del mes

    Actores: Tareas programadas, Contador
    Fase 1
    Tablas: activos.depreciacion
    Reglas en la base: activos.depreciar_mes() (paso 2 línea recta hasta el residual; 1a no repite el mes),
    activos.depreciar_y_registrar() (paso 3 comprobante 5160 contra 1592 en borrador); migración 044
    Endpoints: POST /api/v1/activos/depreciar/?mes=AAAA-MM-DD
    Requerimientos: RQ-21

    Lo mismo que la tarea del día 1. El comprobante queda en borrador: lo contabiliza una persona (FIN-02). Publica
    activos.depreciacion_registrada. Devuelve {mes, total, comprobante} (comprobante None si no había nada que depreciar).
    """
    with transaction.atomic(), connection.cursor() as cur:
        cur.execute('select activos.depreciar_y_registrar(%s)', [mes])
        comprobante = cur.fetchone()[0]
        cur.execute("select coalesce(sum(valor), 0) from activos.depreciacion where mes = date_trunc('month', %s::date)", [mes])
        total = cur.fetchone()[0]
        if comprobante:
            publicar('activos.depreciacion_registrada', 'finanzas.comprobante', comprobante, {'mes': mes.isoformat(), 'total': str(total)})
    return {'mes': mes.replace(day=1), 'total': total, 'comprobante': comprobante}


def act_05_asignar_equipo_trabajador(*, usuario, **datos):
    """ACT-05 · Asignar un equipo a un trabajador

    Actores: Encargado de finca
    Fase 2
    Tablas: personal.asignacion_equipo
    Reglas en la base: formato y permisos de DRF
    Endpoints: CRUD de sus tablas
    Requerimientos: RQ-31, RQ-28

    Parámetros: usuario (quien hace la petición) y **datos (lo que validó el serializer).
    """
    # Por construir. Pasos sugeridos para ACT-05:
    # 1. with transaction.atomic():
    # 3. Guardar con el serializer (el CRUD ya lo hace) o con models.<Clase>.objects.create(...)
    # 4. publicar('activos.<hecho>', '<esquema.tabla>', id, {...}) si otros módulos deben enterarse
    # 5. Devolver el resultado para la respuesta
    raise NotImplementedError('ACT-05: por construir')
