"""Serializers del esquema inventario: convierten los modelos en JSON y el JSON recibido en datos validados.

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


# inventario.unidad_medida <-> JSON en /api/v1/inventario/unidades-medida/
class UnidadMedidaSerializer(ModeloSerializer):
    class Meta:
        model = models.UnidadMedida  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# inventario.categoria_producto <-> JSON en /api/v1/inventario/categorias-producto/
class CategoriaProductoSerializer(ModeloSerializer):
    class Meta:
        model = models.CategoriaProducto  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# inventario.producto <-> JSON en /api/v1/inventario/productos/
class ProductoSerializer(ModeloSerializer):
    class Meta:
        model = models.Producto  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario

    def validate(self, datos):
        """INV-01 paso 2: sin vida útil, los lotes de un perecedero nacerían sin vencimiento y nadie los vigilaría."""
        perecedero = datos.get('perecedero', getattr(self.instance, 'perecedero', False))
        vida = datos.get('vida_util_ambiente_dias', getattr(self.instance, 'vida_util_ambiente_dias', None))
        if perecedero and not vida:
            raise serializers.ValidationError({'vida_util_ambiente_dias': 'Un producto perecedero necesita su vida útil al ambiente'})
        return datos


# inventario.bodega <-> JSON en /api/v1/inventario/bodegas/
class BodegaSerializer(ModeloSerializer):
    class Meta:
        model = models.Bodega  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario

    def validate(self, datos):
        """INV-01 paso 3: el rango de temperatura va de menor a mayor (3a: refrigerada sin sensor se permite)."""
        minima, maxima = (datos.get(c, getattr(self.instance, c, None)) for c in ('temperatura_min_c', 'temperatura_max_c'))
        if minima is not None and maxima is not None and minima >= maxima:
            raise serializers.ValidationError({'temperatura_max_c': 'Debe ser mayor que la temperatura mínima'})
        return datos


# inventario.lote_inventario <-> JSON en /api/v1/inventario/lotes-inventario/
class LoteInventarioSerializer(ModeloSerializer):
    # INV-02: sin código, la base lo arma (SKU-AAAAMMDD-n)
    codigo_lote = serializers.CharField(max_length=30, required=False)
    # INV-02 paso 4: la etiqueta que imprime la PWA (luego PATCH etiquetas/{id}/ con impresa_en)
    etiqueta = serializers.SerializerMethodField()

    class Meta:
        model = models.LoteInventario  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        # la condición sale de la bodega (2a) y las cantidades solo las cambia el kardex
        read_only_fields = SOLO_LECTURA + ('condicion_almacenamiento', 'cantidad_disponible', 'cantidad_reservada', 'estado')

    def get_etiqueta(self, lote):
        # shortcut: una consulta por lote al listar; pasar a prefetch si la lista de lotes se vuelve lenta
        return models.Etiqueta.objects.filter(lote_inventario=lote, anulada=False).values('id', 'codigo', 'impresa_en').first()


# inventario.movimiento_inventario <-> JSON en /api/v1/inventario/movimientos-inventario/
class MovimientoInventarioSerializer(ModeloSerializer):
    # INV-04: por la API solo entran estos; entradas, reservas y ventas las hacen sus casos y el traslado tiene su acción
    TIPOS = ('merma', 'consumo_interno', 'ajuste_entrada', 'ajuste_salida')

    class Meta:
        model = models.MovimientoInventario  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        # costo, documento y usuario los pone el servicio (INV-04)
        read_only_fields = SOLO_LECTURA + ('costo_unitario', 'documento_tipo', 'documento_id', 'usuario')

    def validate_tipo(self, tipo):
        if tipo not in self.TIPOS:
            raise serializers.ValidationError(f'Por aquí solo se registra {", ".join(self.TIPOS)}; el traslado es POST lotes-inventario/{{id}}/trasladar/')
        return tipo


class TrasladoParametros(serializers.Serializer):
    """INV-04 traslado: {bodega} destino."""
    bodega = serializers.PrimaryKeyRelatedField(queryset=models.Bodega.objects.all())


# inventario.etiqueta <-> JSON en /api/v1/inventario/etiquetas/
class EtiquetaSerializer(ModeloSerializer):
    class Meta:
        model = models.Etiqueta  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# inventario.lectura_codigo <-> JSON en /api/v1/inventario/lecturas-codigo/
class LecturaCodigoSerializer(ModeloSerializer):
    # INV-03 paso 2: lo que la PWA muestra del lote escaneado
    lote = serializers.SerializerMethodField()

    class Meta:
        model = models.LecturaCodigo  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        # la base resuelve etiqueta y resultado; el usuario lo pone el servicio (INV-03)
        read_only_fields = SOLO_LECTURA + ('etiqueta', 'resultado', 'usuario')

    def get_lote(self, lectura):
        if lectura.etiqueta_id is None:
            return None
        lote = lectura.etiqueta.lote_inventario
        return {'id': lote.id, 'codigo_lote': lote.codigo_lote, 'producto': lote.producto.nombre, 'estado': lote.estado,
                'fecha_vencimiento': lote.fecha_vencimiento, 'cantidad_disponible': lote.cantidad_disponible}


# inventario.pesaje <-> JSON en /api/v1/inventario/pesajes/
class PesajeSerializer(ModeloSerializer):
    class Meta:
        model = models.Pesaje  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        # el neto (bruto - tara) y el usuario los pone el servicio (INV-03)
        read_only_fields = SOLO_LECTURA + ('peso_neto_kg', 'usuario')


# inventario.conteo_fisico <-> JSON en /api/v1/inventario/conteos/
class ConteoFisicoSerializer(ModeloSerializer):
    # INV-05 paso 3: diferencias por lote (cantidad contada - sistema), las que tienen diferencia o son hallazgo
    diferencias = serializers.SerializerMethodField()

    class Meta:
        model = models.ConteoFisico  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        # el estado cambia con cerrar/ajustar; responsable y fecha los pone el servicio (INV-05)
        read_only_fields = SOLO_LECTURA + ('estado', 'responsable', 'fecha')

    def get_diferencias(self, conteo):
        if conteo.estado == 'en_curso':
            return None
        return [{'lote_inventario': d.lote_inventario_id, 'cantidad_sistema': d.cantidad_sistema, 'cantidad_contada': d.cantidad_contada,
                 'diferencia': d.cantidad_contada - d.cantidad_sistema, 'hallazgo': d.hallazgo, 'movimiento_ajuste': d.movimiento_ajuste_id}
                for d in models.ConteoDetalle.objects.filter(conteo_fisico=conteo).order_by('id')
                if d.hallazgo or d.cantidad_contada != d.cantidad_sistema]


# inventario.conteo_detalle <-> JSON en /api/v1/inventario/conteos/{id}/detalles/
class ConteoDetalleSerializer(ModeloSerializer):
    class Meta:
        model = models.ConteoDetalle  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        # la base pone lo del sistema y el hallazgo; el ajuste lo enlaza ajustar_conteo() (INV-05)
        read_only_fields = SOLO_LECTURA + ('conteo_fisico', 'cantidad_sistema', 'hallazgo', 'movimiento_ajuste')


# inventario.vehiculo <-> JSON en /api/v1/inventario/vehiculos/
class VehiculoSerializer(ModeloSerializer):
    class Meta:
        model = models.Vehiculo  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# inventario.excursion_temperatura <-> JSON en /api/v1/inventario/excursiones-temperatura/
class ExcursionTemperaturaSerializer(ModeloSerializer):
    class Meta:
        model = models.ExcursionTemperatura  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# inventario.bloqueo_lote <-> JSON en /api/v1/inventario/bloqueos-lote/
class BloqueoLoteSerializer(ModeloSerializer):
    class Meta:
        model = models.BloqueoLote  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        # quién y cuándo decidió lo pone la base (INV-07)
        read_only_fields = SOLO_LECTURA + ('decidido_por', 'decidido_en')


class DecisionBloqueo(serializers.Serializer):
    """INV-07 paso 3: {decision, observacion} sobre un lote bloqueado."""
    decision = serializers.ChoiceField(['liberado', 'descartado'])
    observacion = serializers.CharField()


class AlertasParametros(serializers.Serializer):
    """INV-06: ?semaforo= para filtrar las alertas de vencimiento."""
    semaforo = serializers.ChoiceField(['verde', 'amarillo', 'rojo'], required=False)
