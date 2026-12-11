"""Serializers del esquema activos: convierten los modelos en JSON y el JSON recibido en datos validados.

QUÉ HACE UN SERIALIZER
1. Al responder: toma una fila (objeto del modelo) y la convierte en JSON para el frontend.
2. Al recibir (POST, PUT, PATCH): revisa que el JSON traiga los campos obligatorios, con el tipo correcto y
   valores permitidos, antes de enviarlo a la base. La base vuelve a validar las reglas de negocio.

Generado por docs/uml/fuentes/gen_apps.py. Un caso de uso que necesite otros campos crea su propio serializer
aquí mismo, debajo de los generados."""
from rest_framework import serializers

from guayacan.serializadores import ModeloSerializer

from . import models

# Campos que pone la base (identificador, finca, fechas de control): el usuario puede verlos pero no enviarlos
SOLO_LECTURA = ('id', 'predio', 'creado_en', 'actualizado_en')


# activos.activo <-> JSON en /api/v1/activos/activos/
class ActivoSerializer(ModeloSerializer):
    class Meta:
        model = models.Activo  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# activos.plan_mantenimiento <-> JSON en /api/v1/activos/planes-mantenimiento/
class PlanMantenimientoSerializer(ModeloSerializer):
    class Meta:
        model = models.PlanMantenimiento  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# activos.orden_trabajo <-> JSON en /api/v1/activos/ordenes-trabajo/
class OrdenTrabajoSerializer(ModeloSerializer):
    class Meta:
        model = models.OrdenTrabajo  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        # el estado cambia con cerrar; la tarea, los repuestos y el cierre los pone la base (ACT-03)
        read_only_fields = SOLO_LECTURA + ('estado', 'tarea', 'costo_repuestos', 'cerrada_en', 'lectura_cierre')


# activos.repuesto_orden <-> JSON en /api/v1/activos/ordenes-trabajo/{id}/repuestos/
class RepuestoOrdenSerializer(ModeloSerializer):
    class Meta:
        model = models.RepuestoOrden  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        # la orden llega en la ruta; el movimiento de kardex lo crea la base (ACT-03 3a)
        read_only_fields = SOLO_LECTURA + ('orden', 'movimiento')


# activos.uso_activo <-> JSON en /api/v1/activos/usos-activo/
class UsoActivoSerializer(ModeloSerializer):
    class Meta:
        model = models.UsoActivo  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# activos.depreciacion <-> JSON en /api/v1/activos/depreciaciones/
class DepreciacionSerializer(ModeloSerializer):
    class Meta:
        model = models.Depreciacion  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


class GenerarOrdenes(serializers.Serializer):
    """ACT-03: {fecha} para revisar los planes vencidos a esa fecha (hoy si no llega)."""
    fecha = serializers.DateField(required=False)


class CierreOrden(serializers.Serializer):
    """ACT-03 paso 4: lectura del horómetro u odómetro al cerrar (si no, la actual) y costo de la mano de obra."""
    lectura_cierre = serializers.DecimalField(max_digits=10, decimal_places=1, required=False)
    costo_mano_obra = serializers.DecimalField(max_digits=14, decimal_places=2, required=False)


class Mes(serializers.Serializer):
    """ACT-04: ?mes= cualquier día del mes a depreciar."""
    mes = serializers.DateField()
