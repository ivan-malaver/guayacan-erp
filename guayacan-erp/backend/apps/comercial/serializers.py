"""Serializers del esquema comercial: convierten los modelos en JSON y el JSON recibido en datos validados.

QUÉ HACE UN SERIALIZER
1. Al responder: toma una fila (objeto del modelo) y la convierte en JSON para el frontend.
2. Al recibir (POST, PUT, PATCH): revisa que el JSON traiga los campos obligatorios, con el tipo correcto y
   valores permitidos, antes de enviarlo a la base. La base vuelve a validar las reglas de negocio.

Generado por docs/uml/fuentes/gen_apps.py. Un caso de uso que necesite otros campos crea su propio serializer
aquí mismo, debajo de los generados."""
from rest_framework import serializers

from apps.inventario.models import Vehiculo

from . import models

# Campos que pone la base (identificador, finca, fechas de control): el usuario puede verlos pero no enviarlos
SOLO_LECTURA = ('id', 'predio', 'creado_en', 'actualizado_en')


# comercial.lista_precios <-> JSON en /api/v1/comercial/listas-precios/
class ListaPreciosSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.ListaPrecios  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# comercial.precio_producto <-> JSON en /api/v1/comercial/precios-producto/
class PrecioProductoSerializer(serializers.ModelSerializer):
    # VTA-01 2a/2b: acepta el aviso de margen bajo o de cambio grande
    confirmar = serializers.BooleanField(write_only=True, default=False)

    class Meta:
        model = models.PrecioProducto  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        # VTA-01: vigencia y aprobador los pone services.vta_01_gestionar_listas_precios_vigencia
        read_only_fields = SOLO_LECTURA + ('vigente_desde', 'vigente_hasta', 'propuesta_precio', 'aprobado_por')
        extra_kwargs = {'incluye_iva': {'required': False}}  # incluye IVA por defecto


# comercial.propuesta_precio <-> JSON en /api/v1/comercial/propuestas-precio/
class PropuestaPrecioSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.PropuestaPrecio  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        # VTA-02: la decisión solo entra por /aprobar/ o /rechazar/, nunca por PATCH
        read_only_fields = SOLO_LECTURA + ('estado', 'revisado_por', 'revisado_en', 'comentario_revision', 'aplicada_en')


# comercial.pedido <-> JSON en /api/v1/comercial/pedidos/
class PedidoSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.Pedido  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        # VTA-03: el número lo pone la API; el estado y los totales, comercial.confirmar_pedido()
        read_only_fields = SOLO_LECTURA + ('numero', 'estado', 'subtotal', 'descuento', 'impuestos', 'total')
        extra_kwargs = {'forma_pago': {'required': False}, 'valor_domicilio': {'required': False}}  # contado y 0 por defecto


# comercial.pedido_detalle <-> JSON en /api/v1/comercial/pedidos/{id}/lineas/
class PedidoDetalleSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.PedidoDetalle  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        # VTA-03: el pedido llega en la ruta; precio, IVA y total los pone services.guardar_linea
        read_only_fields = SOLO_LECTURA + ('pedido', 'precio_producto', 'precio_unitario', 'tarifa_iva', 'total_linea')
        extra_kwargs = {'descuento': {'required': False, 'default': 0}}


# comercial.factura <-> JSON en /api/v1/comercial/facturas/
class FacturaSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.Factura  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        # El saldo lo pone la base (nace igual al total) y solo lo mueven los pagos confirmados (VTA-07)
        read_only_fields = SOLO_LECTURA + ('saldo',)
        extra_kwargs = {'estado_dian': {'required': False}}  # la base pone 'pendiente'


# comercial.pago <-> JSON en /api/v1/comercial/pagos/
class PagoSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.Pago  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        # El pago nace pendiente; se confirma o reversa con POST /pagos/{id}/confirmar/ o /reversar/ (VTA-07)
        read_only_fields = SOLO_LECTURA + ('estado', 'confirmado_por')


class ReversoSerializer(serializers.Serializer):
    """VTA-07 3a: por qué se reversa el pago (se le avisa al vendedor)."""
    motivo = serializers.CharField(max_length=300)


# comercial.entrega <-> JSON en /api/v1/comercial/entregas/
class EntregaSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.Entrega  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        # El estado y sus fechas solo cambian con POST /entregas/{id}/estado/ (VTA-05)
        read_only_fields = SOLO_LECTURA + ('estado', 'fecha_salida', 'fecha_entrega', 'motivo_falla')


class DespachoSerializer(serializers.Serializer):
    """VTA-05: los lotes que escaneó el operario al empacar y quién lleva el pedido."""
    lotes = serializers.ListField(child=serializers.CharField(max_length=30), min_length=1)  # códigos de lote leídos
    responsable = serializers.CharField(max_length=120)
    vehiculo = serializers.PrimaryKeyRelatedField(queryset=Vehiculo.objects.all(), required=False)


class EstadoEntregaSerializer(serializers.Serializer):
    """VTA-05: el conductor marca en ruta, entregada (con foto o firma) o fallida (con el motivo)."""
    estado = serializers.ChoiceField(choices=['en_ruta', 'entregada', 'fallida'])
    evidencia_url = serializers.CharField(max_length=300, required=False)
    motivo_falla = serializers.CharField(max_length=300, required=False)


# comercial.reserva_lote <-> JSON en /api/v1/comercial/reservas-lote/
class ReservaLoteSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.ReservaLote  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# comercial.retiro_lote <-> JSON en /api/v1/comercial/retiros-lote/
class RetiroLoteSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.RetiroLote  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        # VTA-12: se abre con lote y motivo; el resto lo ponen comercial.abrir_retiro() y /cerrar/
        read_only_fields = SOLO_LECTURA + ('estado', 'abierto_por', 'cerrado_en')


# comercial.retiro_aviso <-> JSON en /api/v1/comercial/retiros-aviso/
class RetiroAvisoSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.RetiroAviso  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        # VTA-12: cliente, pedido y cantidad los pone comercial.abrir_retiro(); se registran el aviso y lo devuelto
        read_only_fields = SOLO_LECTURA + ('retiro_lote', 'cliente', 'pedido', 'cantidad')


# comercial.pedido_recurrente <-> JSON en /api/v1/comercial/pedidos-recurrente/
class PedidoRecurrenteSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.PedidoRecurrente  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario
        extra_kwargs = {c: {'required': False} for c in ('canal', 'forma_pago', 'activo')}  # whatsapp, contado y activo por defecto


# comercial.pedido_recurrente_detalle <-> JSON en /api/v1/comercial/pedidos-recurrente-detalle/
class PedidoRecurrenteDetalleSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.PedidoRecurrenteDetalle  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# comercial.permuta <-> JSON en /api/v1/comercial/permutas/
class PermutaSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.Permuta  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA + ('registrado_por',)  # VTA-10: lo pone el servicio


# comercial.huella_trazabilidad <-> JSON en /api/v1/comercial/huellas-trazabilidad/
class HuellaTrazabilidadSerializer(serializers.ModelSerializer):
    class Meta:
        model = models.HuellaTrazabilidad  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario
