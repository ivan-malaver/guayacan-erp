"""Serializers del esquema seguridad: convierten los modelos en JSON y el JSON recibido en datos validados.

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


# seguridad.factor_autenticacion <-> JSON en /api/v1/seguridad/factores-autenticacion/
class FactorAutenticacionSerializer(ModeloSerializer):
    class Meta:
        model = models.FactorAutenticacion  # tabla que representa
        exclude = ('secreto_ref',)  # la referencia al secreto del segundo factor nunca sale por la API
        read_only_fields = SOLO_LECTURA


# seguridad.sesion_usuario <-> JSON en /api/v1/seguridad/sesiones-usuario/
class SesionUsuarioSerializer(ModeloSerializer):
    class Meta:
        model = models.SesionUsuario  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# seguridad.intento_acceso <-> JSON en /api/v1/seguridad/intentos-acceso/
class IntentoAccesoSerializer(ModeloSerializer):
    class Meta:
        model = models.IntentoAcceso  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# seguridad.regla_deteccion <-> JSON en /api/v1/seguridad/reglas-deteccion/
class ReglaDeteccionSerializer(ModeloSerializer):
    class Meta:
        model = models.ReglaDeteccion  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# seguridad.bloqueo <-> JSON en /api/v1/seguridad/bloqueos/
class BloqueoSerializer(ModeloSerializer):
    class Meta:
        model = models.Bloqueo  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA + ('levantado_por', 'motivo_levantamiento')  # SEG-05: se levanta con /levantar/


# seguridad.senuelo <-> JSON en /api/v1/seguridad/senuelos/
class SenueloSerializer(ModeloSerializer):
    class Meta:
        model = models.Senuelo  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# seguridad.alerta_seguridad <-> JSON en /api/v1/seguridad/alertas-seguridad/
class AlertaSeguridadSerializer(ModeloSerializer):
    class Meta:
        model = models.AlertaSeguridad  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        # SEG-04: de una alerta solo se registra su atención (estado e incidente); 3a: la severidad no se rebaja
        read_only_fields = tuple(f.name for f in models.AlertaSeguridad._meta.fields if f.name not in ('estado', 'incidente'))


# seguridad.incidente <-> JSON en /api/v1/seguridad/incidentes/
class IncidenteSerializer(ModeloSerializer):
    class Meta:
        model = models.Incidente  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA + ('abierto_en', 'cerrado_en')  # SEG-04: las pone la base


# seguridad.ejecucion_prueba <-> JSON en /api/v1/seguridad/ejecuciones-prueba/
class EjecucionPruebaSerializer(ModeloSerializer):
    class Meta:
        model = models.EjecucionPrueba  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# seguridad.copia_seguridad <-> JSON en /api/v1/seguridad/copias-seguridad/
class CopiaSeguridadSerializer(ModeloSerializer):
    class Meta:
        model = models.CopiaSeguridad  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


class RevocarFactoresSerializer(serializers.Serializer):
    """SEG-02 5a: a quién se le revoca el doble factor."""
    usuario = serializers.IntegerField()
