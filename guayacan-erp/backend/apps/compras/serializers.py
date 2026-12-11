"""Serializers del esquema compras: convierten los modelos en JSON y el JSON recibido en datos validados.

QUÉ HACE UN SERIALIZER
1. Al responder: toma una fila (objeto del modelo) y la convierte en JSON para el frontend.
2. Al recibir (POST, PUT, PATCH): revisa que el JSON traiga los campos obligatorios, con el tipo correcto y
   valores permitidos, antes de enviarlo a la base. La base vuelve a validar las reglas de negocio.

Generado por docs/uml/fuentes/gen_apps.py. Un caso de uso que necesite otros campos crea su propio serializer
aquí mismo, debajo de los generados."""
from rest_framework import serializers

from apps.inventario.models import Bodega
from guayacan.serializadores import ModeloSerializer

from . import models

# Campos que pone la base (identificador, finca, fechas de control): el usuario puede verlos pero no enviarlos
SOLO_LECTURA = ('id', 'predio', 'creado_en', 'actualizado_en')


# compras.orden_compra <-> JSON en /api/v1/compras/ordenes-compra/
class OrdenCompraSerializer(ModeloSerializer):
    fecha = serializers.DateField(required=False)  # CMP-02: si no llega, la base pone hoy

    class Meta:
        model = models.OrdenCompra  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        # consecutivo y total los pone la base; estado, aprobación y anulación van por sus acciones (CMP-02)
        read_only_fields = SOLO_LECTURA + ('numero', 'estado', 'total', 'aprobado_por', 'motivo_anulacion')


# compras.orden_compra_detalle <-> JSON en /api/v1/compras/ordenes-compra/{id}/lineas/
class OrdenCompraDetalleSerializer(ModeloSerializer):
    class Meta:
        model = models.OrdenCompraDetalle  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        # la orden llega en la ruta y lo recibido lo registra CMP-03
        read_only_fields = SOLO_LECTURA + ('orden_compra', 'cantidad_recibida', 'rechazada', 'observacion_recepcion')


# compras.cotizacion_proveedor <-> JSON en /api/v1/compras/cotizaciones-proveedor/
class CotizacionProveedorSerializer(ModeloSerializer):
    class Meta:
        model = models.CotizacionProveedor  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# compras.precio_mercado <-> JSON en /api/v1/compras/precios-mercado/
class PrecioMercadoSerializer(ModeloSerializer):
    class Meta:
        model = models.PrecioMercado  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# compras.documento_soporte <-> JSON en /api/v1/compras/documentos-soporte/
class DocumentoSoporteSerializer(ModeloSerializer):
    fecha = serializers.DateField(required=False)  # CMP-04: si no llega, la base pone hoy

    class Meta:
        model = models.DocumentoSoporte  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        # consecutivo DS-n de la base; la respuesta de la DIAN la guarda transmitir (CMP-04)
        read_only_fields = SOLO_LECTURA + ('prefijo', 'numero', 'cuds', 'estado_dian', 'xml_url', 'motivo_rechazo')


class ComparacionParametros(serializers.Serializer):
    """CMP-01: ?producto= para comparar un solo producto."""
    producto = serializers.IntegerField(required=False)


class Motivo(serializers.Serializer):
    """CMP-02 2a: {motivo} para anular una orden."""
    motivo = serializers.CharField()


class RecepcionLinea(serializers.Serializer):
    """CMP-03: lo que llegó de una línea, o su rechazo con observación (1b)."""
    linea = serializers.IntegerField()
    cantidad = serializers.DecimalField(max_digits=12, decimal_places=2, required=False)
    bodega = serializers.PrimaryKeyRelatedField(queryset=Bodega.objects.all(), required=False)
    fecha_produccion = serializers.DateField(required=False)
    rechazar = serializers.BooleanField(default=False)
    observacion = serializers.CharField(required=False)

    def validate(self, datos):
        if not datos['rechazar'] and ('cantidad' not in datos or 'bodega' not in datos):
            raise serializers.ValidationError('Lo recibido lleva cantidad y bodega')
        return datos


class Recepcion(serializers.Serializer):
    """CMP-03: {lineas: [...]} recibidas en una sola entrega."""
    lineas = RecepcionLinea(many=True, allow_empty=False)
