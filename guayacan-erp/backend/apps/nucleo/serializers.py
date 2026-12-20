"""Serializers del esquema nucleo: convierten los modelos en JSON y el JSON recibido en datos validados.

QUÉ HACE UN SERIALIZER
1. Al responder: toma una fila (objeto del modelo) y la convierte en JSON para el frontend.
2. Al recibir (POST, PUT, PATCH): revisa que el JSON traiga los campos obligatorios, con el tipo correcto y
   valores permitidos, antes de enviarlo a la base. La base vuelve a validar las reglas de negocio.

Generado por docs/uml/fuentes/gen_apps.py. Un caso de uso que necesite otros campos crea su propio serializer
aquí mismo, debajo de los generados."""
from decimal import Decimal

from rest_framework import serializers

from guayacan.serializadores import ModeloSerializer

from . import models

# Campos que pone la base (identificador, finca, fechas de control): el usuario puede verlos pero no enviarlos
SOLO_LECTURA = ('id', 'predio', 'creado_en', 'actualizado_en')


# Usuario: nunca se devuelve la contraseña (ni siquiera cifrada)
class UsuarioSerializer(ModeloSerializer):
    class Meta:
        model = models.Usuario
        exclude = ('password',)  # todos los campos menos la contraseña
        # NUC-02: nadie se vuelve superusuario por la API
        read_only_fields = ('id', 'last_login', 'creado_en', 'actualizado_en', 'es_superusuario')
        # 1a: el correo repetido no es error; el servicio reutiliza el usuario
        extra_kwargs = {'correo': {'validators': []}}


# nucleo.rol <-> JSON en /api/v1/nucleo/roles/
class RolSerializer(ModeloSerializer):
    class Meta:
        model = models.Rol  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# nucleo.permiso <-> JSON en /api/v1/nucleo/permisos/
class PermisoSerializer(ModeloSerializer):
    class Meta:
        model = models.Permiso  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# nucleo.rol_permiso <-> JSON en /api/v1/nucleo/roles/{id}/permisos/
class RolPermisoSerializer(ModeloSerializer):
    class Meta:
        model = models.RolPermiso  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA + ('rol',)  # el rol llega en la ruta /roles/{id}/permisos/


# nucleo.usuario_rol <-> JSON en /api/v1/nucleo/usuarios/{id}/roles/
class UsuarioRolSerializer(ModeloSerializer):
    class Meta:
        model = models.UsuarioRol  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA + ('usuario',)  # el usuario llega en la ruta /usuarios/{id}/roles/


# nucleo.parametro <-> JSON en /api/v1/nucleo/parametros/
class ParametroSerializer(ModeloSerializer):
    class Meta:
        model = models.Parametro  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA + ('vigente_hasta',)  # NUC-03: la cierra la base al llegar el valor nuevo


# nucleo.auditoria <-> JSON en /api/v1/nucleo/auditoria/
class AuditoriaSerializer(ModeloSerializer):
    class Meta:
        model = models.Auditoria  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# nucleo.evento_salida <-> JSON en /api/v1/nucleo/eventos-salida/
class EventoSalidaSerializer(ModeloSerializer):
    class Meta:
        model = models.EventoSalida  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# nucleo.predio <-> JSON en /api/v1/nucleo/predios/
class PredioSerializer(ModeloSerializer):
    class Meta:
        model = models.Predio  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA + ('es_practica',)  # la finca de aprendizaje (NUC-08) no se marca por la API


# nucleo.zona <-> JSON en /api/v1/nucleo/zonas/
class ZonaSerializer(ModeloSerializer):
    class Meta:
        model = models.Zona  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# nucleo.dispositivo_captura <-> JSON en /api/v1/nucleo/dispositivos-captura/
class DispositivoCapturaSerializer(ModeloSerializer):
    class Meta:
        model = models.DispositivoCaptura  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# nucleo.sincronizacion <-> JSON en /api/v1/nucleo/sincronizaciones/
class SincronizacionSerializer(ModeloSerializer):
    class Meta:
        model = models.Sincronizacion  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# nucleo.funcionalidad <-> JSON en /api/v1/nucleo/funcionalidades/
class FuncionalidadSerializer(ModeloSerializer):
    class Meta:
        model = models.Funcionalidad  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        # NUC-04: solo se enciende o se apaga; quién y cuándo lo pone nucleo.registrar_activacion()
        read_only_fields = SOLO_LECTURA + ('codigo', 'descripcion', 'fase', 'requiere_equipo', 'activada_por', 'activada_en')


# nucleo.nota_voz <-> JSON en /api/v1/nucleo/notas-voz/
class NotaVozSerializer(ModeloSerializer):
    class Meta:
        model = models.NotaVoz  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        # NUC-07: quién grabó lo pone la base; el estado y el registro creado solo cambian al confirmar o descartar
        read_only_fields = SOLO_LECTURA + ('usuario', 'estado', 'registro_tabla', 'registro_id')


class ConfirmarNotaVozSerializer(serializers.Serializer):
    """NUC-07 paso 4: el operario confirma tal cual o corrige los valores propuestos."""
    valores = serializers.DictField(required=False)


# nucleo.llave_api <-> JSON en /api/v1/nucleo/llaves-api/
class LlaveApiSerializer(ModeloSerializer):
    class Meta:
        model = models.LlaveApi  # tabla que representa
        exclude = ('hash_llave',)  # NUC-10: la huella de la llave no sale de la base
        read_only_fields = SOLO_LECTURA + ('prefijo', 'ultimo_uso')  # el prefijo lo genera nuc_10_crear_llave()


class PedidoB2BSerializer(serializers.Serializer):
    """NUC-10 paso 4: el pedido que envía el sistema del cliente (productos por SKU, como salen en el catálogo)."""

    class Linea(serializers.Serializer):
        sku = serializers.CharField()
        cantidad = serializers.DecimalField(max_digits=12, decimal_places=3, min_value=Decimal('0.001'))

    lineas = Linea(many=True, allow_empty=False)
    fecha_entrega_programada = serializers.DateField(required=False)
    direccion_entrega = serializers.CharField(max_length=200, required=False)


# nucleo.webhook_suscripcion <-> JSON en /api/v1/nucleo/webhooks-suscripcion/
class WebhookSuscripcionSerializer(ModeloSerializer):
    class Meta:
        model = models.WebhookSuscripcion  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA + ('fallos_seguidos',)  # NUC-10 4b: los cuenta el despachador de webhooks


# nucleo.webhook_entrega <-> JSON en /api/v1/nucleo/webhooks-entrega/
class WebhookEntregaSerializer(ModeloSerializer):
    class Meta:
        model = models.WebhookEntrega  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario
