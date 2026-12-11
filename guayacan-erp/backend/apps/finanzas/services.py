"""Casos de uso del esquema finanzas: una función por caso de uso.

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
import json
from decimal import Decimal

from django.db import connection, transaction
from rest_framework.exceptions import NotFound, ValidationError

from guayacan.db import consultar
from guayacan.eventos import publicar

from . import models


def fin_01_configurar_plan_cuentas_centros_costo(*, usuario, **datos):
    """FIN-01 · Configurar el plan de cuentas y los centros de costo

    Actores: Contador
    Fase 1
    Tablas: finanzas.cuenta_contable, finanzas.centro_costo
    Reglas en la base: formato y permisos de DRF
    Endpoints: CRUD de sus tablas
    Requerimientos: RF-17

    Parámetros: usuario (quien hace la petición) y **datos (lo que validó el serializer).
    """
    # Por construir. Pasos sugeridos para FIN-01:
    # 1. with transaction.atomic():
    # 3. Guardar con el serializer (el CRUD ya lo hace) o con models.<Clase>.objects.create(...)
    # 4. publicar('finanzas.<hecho>', '<esquema.tabla>', id, {...}) si otros módulos deben enterarse
    # 5. Devolver el resultado para la respuesta
    raise NotImplementedError('FIN-01: por construir')


def fin_02_contabilizar_comprobante(*, usuario, comprobante_id):
    """FIN-02 · Contabilizar un comprobante

    Actores: Contador; secundarios: Asistente contable (IA)
    Fase 1
    Tablas: finanzas.comprobante, finanzas.movimiento_contable
    Reglas en la base: finanzas.proteger_comprobante() (periodo abierto; solo una persona contabiliza, migración 021),
    finanzas.validar_cuadre() (débitos = créditos, diferida), finanzas.proteger_movimiento() (contabilizado no se edita)
    Endpoints: CRUD de sus tablas (borrador); POST /api/v1/finanzas/comprobantes/{id}/contabilizar/
    Requerimientos: RF-17, RNF-13

    El contador (o el asistente contable) arma el borrador y sus movimientos por el CRUD; el contador lo contabiliza.
    La base exige el cuadre y el periodo abierto, y registra quién lo aprobó y cuándo. Devuelve el comprobante.
    """
    with transaction.atomic():
        comprobante = models.Comprobante.objects.select_for_update().filter(pk=comprobante_id).first()
        if not comprobante:
            raise NotFound(f'No hay comprobante {comprobante_id}')
        if comprobante.estado != 'borrador':  # sin esto la base respondería con el mensaje de anular, que confunde
            raise ValidationError({'estado': f'El comprobante ya está {comprobante.estado}'})
        comprobante.estado = 'contabilizado'
        comprobante.save(update_fields=['estado'])
        with connection.cursor() as cur:
            cur.execute('set constraints all immediate')  # el cuadre es diferido: que falle aquí y dé 422, no al confirmar
        comprobante.refresh_from_db()
        publicar('finanzas.comprobante_contabilizado', 'finanzas.comprobante', comprobante.id,
                 {'tipo': comprobante.tipo, 'numero': comprobante.numero, 'fecha': str(comprobante.fecha)})
    return comprobante


def fin_03_anular_comprobante_registrar_nota(*, usuario, comprobante_id, motivo):
    """FIN-03 · Anular un comprobante o registrar una nota

    Actores: Contador
    Fase 1
    Tablas: finanzas.comprobante
    Reglas en la base: finanzas.proteger_comprobante() (motivo obligatorio, periodo abierto, solo una persona anula,
    migración 022)
    Endpoints: POST /api/v1/finanzas/comprobantes/{id}/anular/ {motivo}
    Requerimientos: RNF-13

    Anula un comprobante contabilizado, o descarta un borrador, sin borrar la historia. La nota contable que corrige no
    pasa por aquí: es un comprobante nota_contable (origen_tabla 'finanzas.comprobante', origen_id el corregido) que se
    arma por el CRUD y se contabiliza con FIN-02. Devuelve el comprobante anulado.
    """
    with transaction.atomic():
        comprobante = models.Comprobante.objects.select_for_update().filter(pk=comprobante_id).first()
        if not comprobante:
            raise NotFound(f'No hay comprobante {comprobante_id}')
        if comprobante.estado == 'anulado':  # sin esto anular otra vez repetiría el evento
            raise ValidationError({'estado': 'El comprobante ya está anulado'})
        estaba = comprobante.estado
        comprobante.estado, comprobante.motivo_anulacion = 'anulado', motivo
        comprobante.save(update_fields=['estado', 'motivo_anulacion'])
        publicar('finanzas.comprobante_anulado', 'finanzas.comprobante', comprobante.id,
                 {'tipo': comprobante.tipo, 'numero': comprobante.numero, 'estaba': estaba, 'motivo': motivo})
    return comprobante


def fin_04_cerrar_periodo_contable(*, usuario, periodo_id):
    """FIN-04 · Cerrar el periodo contable

    Actores: Contador; secundarios: Tareas programadas
    Fase 1
    Tablas: finanzas.periodo_contable, finanzas.estado_financiero
    Reglas en la base: finanzas.proteger_periodo() (sin borradores del mes, balance cuadrado, solo una persona; congela
    el estado de resultados y el balance; cerrado no se reabre, migración 023), finanzas.proteger_comprobante()
    Endpoints: POST /api/v1/finanzas/periodos-contable/{id}/cerrar/
    Requerimientos: RNF-13

    El contador revisa el mes (depreciación y nómina causadas) y lo cierra; la base lista los borradores que lo impiden
    y guarda los estados congelados. Devuelve el periodo cerrado.
    """
    with transaction.atomic():
        periodo = models.PeriodoContable.objects.select_for_update().filter(pk=periodo_id).first()
        if not periodo:
            raise NotFound(f'No hay periodo contable {periodo_id}')
        if periodo.estado == 'cerrado':  # sin esto la base respondería 422 'no se reabre'; es un estado, no una regla
            raise ValidationError({'estado': f'El periodo {periodo.anio}-{periodo.mes} ya está cerrado'})
        periodo.estado = 'cerrado'
        periodo.save(update_fields=['estado'])
        periodo.refresh_from_db()
        publicar('finanzas.periodo_cerrado', 'finanzas.periodo_contable', periodo.id, {'anio': periodo.anio, 'mes': periodo.mes})
    return periodo


def fin_05_clasificar_costos_distribuirlos_actividades(*, usuario, **datos):
    """FIN-05 · Clasificar costos y distribuirlos por actividades

    Actores: Contador
    Fase 2
    Tablas: finanzas.clasificacion_costo, finanzas.actividad_costo, finanzas.asignacion_costo, finanzas.costo_estandar
    Reglas en la base: finanzas.validar_clasificacion(), finanzas.distribuir_costos()
    Endpoints: CRUD de sus tablas
    Requerimientos: RF-18, RQ-38

    Parámetros: usuario (quien hace la petición) y **datos (lo que validó el serializer).
    """
    # Por construir. Pasos sugeridos para FIN-05:
    # 1. with transaction.atomic():
    # 3. Llamar a la base: finanzas.validar_clasificacion(), finanzas.distribuir_costos()
    # 4. publicar('finanzas.<hecho>', '<esquema.tabla>', id, {...}) si otros módulos deben enterarse
    # 5. Devolver el resultado para la respuesta
    raise NotImplementedError('FIN-05: por construir')


def fin_06_elaborar_aprobar_presupuesto_maestro(*, usuario, **datos):
    """FIN-06 · Elaborar y aprobar el presupuesto maestro

    Actores: Contador, Familia
    Fase 2
    Tablas: finanzas.presupuesto, finanzas.premisa_presupuesto, finanzas.presupuesto_detalle
    Reglas en la base: finanzas.validar_presupuesto_detalle()
    Endpoints: CRUD de sus tablas
    Requerimientos: RQ-38, RNF-13

    Parámetros: usuario (quien hace la petición) y **datos (lo que validó el serializer).
    """
    # Por construir. Pasos sugeridos para FIN-06:
    # 1. with transaction.atomic():
    # 3. Llamar a la base: finanzas.validar_presupuesto_detalle()
    # 4. publicar('finanzas.<hecho>', '<esquema.tabla>', id, {...}) si otros módulos deben enterarse
    # 5. Devolver el resultado para la respuesta
    raise NotImplementedError('FIN-06: por construir')


def _jsonb(sql_texto, parametros):
    """Una función de la base que devuelve jsonb; Django la entrega como texto. Decimal para no perder centavos."""
    with connection.cursor() as cur:
        cur.execute(sql_texto, parametros)
        return json.loads(cur.fetchone()[0], parse_float=Decimal)


def fin_07_generar_estados_financieros(*, usuario, desde, hasta, centro=None):
    """FIN-07 · Generar los estados financieros (estado de resultados)

    Actores: Contador, Familia
    Fase 2
    Tablas: finanzas.estado_financiero (los congela FIN-04 al cerrar el mes)
    Reglas en la base: finanzas.estado_resultados() (costeo variable: margen de contribución, utilidad operacional y
    neta, EBITDA), finanzas.balance_general(), finanzas.saldo()
    Endpoints: GET /api/v1/finanzas/estado-resultados/?desde=&hasta=&centro=; GET /api/v1/finanzas/balance/?hasta=
    Requerimientos: RF-17, RQ-38

    Se calcula siempre en vivo: un mes cerrado ya no cambia, así que coincide con lo congelado. centro es el id de un
    centro de costo (la línea); sin él, el total. Devuelve el estado de resultados.
    """
    return _jsonb('select finanzas.estado_resultados(%s, %s, %s)', [desde, hasta, centro])


def balance_general(*, usuario, hasta):
    """FIN-07 · Balance general a una fecha, con la diferencia entre activo y pasivo + patrimonio.

    2a: si no cuadra se avisa al contador con el evento finanzas.balance_descuadrado, una vez por fecha y finca (así
    abrir el balance varias veces no repite el aviso). Devuelve el balance.
    """
    balance = _jsonb('select finanzas.balance_general(%s)', [hasta])
    balance['diferencia'] = balance['activo_total'] - balance['pasivo_total'] - balance['patrimonio']
    if not balance['cuadra']:
        predio, avisado = consultar("select nucleo.predio_actual() predio, exists (select 1 from nucleo.evento_salida "
                                    "where tipo_evento = 'finanzas.balance_descuadrado' and carga->>'hasta' = %s) avisado",
                                    [str(hasta)])[0].values()
        if not avisado:
            publicar('finanzas.balance_descuadrado', 'nucleo.predio', predio, {'hasta': str(hasta), 'diferencia': balance['diferencia']})
    return balance


def fin_08_calcular_indicadores_consultar_tablero(*, usuario, desde, hasta):
    """FIN-08 · Calcular indicadores y consultar el tablero

    Actores: Familia, Tareas programadas; secundarios: Analista de negocio (IA)
    Fase 2
    Tablas: finanzas.indicador, finanzas.valor_indicador, estrategia.objetivo
    Reglas en la base: finanzas.calcular_indicadores() (semáforo contra la meta; 2a sin meta = 'sin_meta'; recalcular
    reemplaza los valores del periodo, migración 025)
    Endpoints: POST /api/v1/finanzas/indicadores/calcular/ {desde, hasta}; GET /api/v1/finanzas/valores-indicador/?hasta=
    Requerimientos: RF-17, RF-18, RQ-38

    La tarea del día 2 calcula el mes anterior en la base; aquí se recalcula a pedido. Publica
    finanzas.indicadores_calculados con los rojos para el Analista de negocio (IA-04). Devuelve los valores del periodo.
    """
    with transaction.atomic():
        with connection.cursor() as cur:
            cur.execute('select finanzas.calcular_indicadores(%s, %s)', [desde, hasta])
        valores = models.ValorIndicador.objects.filter(desde=desde, hasta=hasta, centro_costo__isnull=True).select_related('indicador')
        predio = consultar('select nucleo.predio_actual() predio')[0]['predio']
        publicar('finanzas.indicadores_calculados', 'nucleo.predio', predio,
                 {'desde': str(desde), 'hasta': str(hasta), 'rojos': [v.indicador.codigo for v in valores if v.semaforo == 'rojo']})
    return valores


def fin_09_analizar_estados_vertical_horizontal_fuentes(*, usuario, **datos):
    """FIN-09 · Analizar estados: vertical, horizontal, fuentes y usos

    Actores: Contador, Familia; secundarios: Analista de negocio (IA)
    Fase 2
    Tablas: finanzas.cuenta_contable, finanzas.movimiento_contable
    Reglas en la base: finanzas.analisis_vertical_horizontal(), finanzas.fuentes_usos()
    Endpoints: GET /api/v1/finanzas/analisis/?a=&b=; GET /api/v1/finanzas/fuentes-usos/?a=&b=
    Requerimientos: RQ-38

    Parámetros: usuario (quien hace la petición) y **datos (lo que validó el serializer).
    """
    # Por construir. Pasos sugeridos para FIN-09:
    # 1. with transaction.atomic():
    # 3. Llamar a la base: finanzas.analisis_vertical_horizontal(), finanzas.fuentes_usos()
    # 4. publicar('finanzas.<hecho>', '<esquema.tabla>', id, {...}) si otros módulos deben enterarse
    # 5. Devolver el resultado para la respuesta
    raise NotImplementedError('FIN-09: por construir')


def fin_10_calcular_punto_equilibrio_palancas(*, usuario, **datos):
    """FIN-10 · Calcular punto de equilibrio y palancas

    Actores: Familia; secundarios: Estratega (IA)
    Fase 2
    Tablas: ninguna propia
    Reglas en la base: finanzas.palancas()
    Endpoints: GET /api/v1/finanzas/palancas/?q=&p=&cv=&cf=&i=
    Requerimientos: RQ-38, RQ-37

    Parámetros: usuario (quien hace la petición) y **datos (lo que validó el serializer).
    """
    # Por construir. Pasos sugeridos para FIN-10:
    # 1. with transaction.atomic():
    # 3. Llamar a la base: finanzas.palancas()
    # 4. publicar('finanzas.<hecho>', '<esquema.tabla>', id, {...}) si otros módulos deben enterarse
    # 5. Devolver el resultado para la respuesta
    raise NotImplementedError('FIN-10: por construir')


def fin_11_gestionar_anticipos_proveedores(*, usuario, **datos):
    """FIN-11 · Gestionar anticipos a proveedores

    Actores: Contador
    Fase 2
    Tablas: finanzas.anticipo_proveedor, finanzas.aplicacion_anticipo
    Reglas en la base: finanzas.aplicar_anticipo(), finanzas.preparar_anticipo()
    Endpoints: CRUD de sus tablas
    Requerimientos: RQ-38

    Parámetros: usuario (quien hace la petición) y **datos (lo que validó el serializer).
    """
    # Por construir. Pasos sugeridos para FIN-11:
    # 1. with transaction.atomic():
    # 3. Llamar a la base: finanzas.aplicar_anticipo(), finanzas.preparar_anticipo()
    # 4. publicar('finanzas.<hecho>', '<esquema.tabla>', id, {...}) si otros módulos deben enterarse
    # 5. Devolver el resultado para la respuesta
    raise NotImplementedError('FIN-11: por construir')


def fin_12_emitir_informe_indicadores_para_credito(*, usuario, **datos):
    """FIN-12 · Emitir un informe de indicadores para crédito

    Actores: Familia; secundarios: Sistema del cliente B2B
    Fase 3 · función indicadores_credito
    Tablas: finanzas.reporte_indicadores
    Reglas en la base: finanzas.validar_reporte_indicadores()
    Endpoints: CRUD de sus tablas
    Requerimientos: RQ-38, RNF-13

    Parámetros: usuario (quien hace la petición) y **datos (lo que validó el serializer).
    """
    # Por construir. Pasos sugeridos para FIN-12:
    # 1. with transaction.atomic():
    # 2. La función «indicadores_credito» debe estar encendida en la finca (la base lo exige con nucleo.exigir_funcion)
    # 3. Llamar a la base: finanzas.validar_reporte_indicadores()
    # 4. publicar('finanzas.<hecho>', '<esquema.tabla>', id, {...}) si otros módulos deben enterarse
    # 5. Devolver el resultado para la respuesta
    raise NotImplementedError('FIN-12: por construir')
