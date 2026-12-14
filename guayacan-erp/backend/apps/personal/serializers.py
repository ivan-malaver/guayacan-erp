"""Serializers del esquema personal: convierten los modelos en JSON y el JSON recibido en datos validados.

QUÉ HACE UN SERIALIZER
1. Al responder: toma una fila (objeto del modelo) y la convierte en JSON para el frontend.
2. Al recibir (POST, PUT, PATCH): revisa que el JSON traiga los campos obligatorios, con el tipo correcto y
   valores permitidos, antes de enviarlo a la base. La base vuelve a validar las reglas de negocio.

Generado por docs/uml/fuentes/gen_apps.py. Un caso de uso que necesite otros campos crea su propio serializer
aquí mismo, debajo de los generados."""
from django.utils import timezone
from rest_framework import serializers

from guayacan.serializadores import ModeloSerializer

from . import models

# Campos que pone la base (identificador, finca, fechas de control): el usuario puede verlos pero no enviarlos
SOLO_LECTURA = ('id', 'predio', 'creado_en', 'actualizado_en')


# personal.cuadrilla <-> JSON en /api/v1/personal/cuadrillas/
class CuadrillaSerializer(ModeloSerializer):
    class Meta:
        model = models.Cuadrilla  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# personal.cuadrilla_miembro <-> JSON en /api/v1/personal/cuadrillas-miembro/
class CuadrillaMiembroSerializer(ModeloSerializer):
    class Meta:
        model = models.CuadrillaMiembro  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# personal.turno <-> JSON en /api/v1/personal/turnos/
class TurnoSerializer(ModeloSerializer):
    class Meta:
        model = models.Turno  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# personal.ausencia <-> JSON en /api/v1/personal/ausencias/
class AusenciaSerializer(ModeloSerializer):
    class Meta:
        model = models.Ausencia  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA + ('aprobada_por',)  # PER-08: la aprueba quien la registra


# personal.plantilla_tarea <-> JSON en /api/v1/personal/plantillas-tarea/
class PlantillaTareaSerializer(ModeloSerializer):
    class Meta:
        model = models.PlantillaTarea  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# personal.tarea <-> JSON en /api/v1/personal/tareas/
class TareaSerializer(ModeloSerializer):
    class Meta:
        model = models.Tarea  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        # PER-04/06: quién aprobó y las horas los pone la base con el usuario de la sesión; si el cliente los enviara,
        # podría aprobar a nombre de otra persona
        read_only_fields = SOLO_LECTURA + ('aprobado_por', 'aprobado_en', 'iniciada_en', 'terminada_en')

    def validate_estado(self, estado):
        if estado in ('aprobada', 'devuelta'):
            raise serializers.ValidationError('Se aprueba con /aprobar/ y se devuelve con /devolver/ (PER-06)')
        return estado


# personal.paso_tarea <-> JSON en /api/v1/personal/tareas/{id}/pasos/
class GenerarDiaSerializer(serializers.Serializer):
    """PER-03: el día que se genera (por omisión hoy); un día pasado no, serían tareas atrasadas que nadie hará."""
    fecha = serializers.DateField(required=False)

    def validate_fecha(self, fecha):
        if fecha < timezone.localdate():
            raise serializers.ValidationError('Solo se generan tareas de hoy en adelante')
        return fecha


class PublicarCronogramaSerializer(serializers.Serializer):
    """PER-07 5b: permitir_huecos=true publica aunque falte cobertura (los huecos vuelven como advertencia)."""
    permitir_huecos = serializers.BooleanField(required=False, allow_null=True, default=None)


class RevisionTareaSerializer(serializers.Serializer):
    """PER-06: lo que envía el aprobador en /aprobar/ (comentario opcional) o /devolver/ (motivo obligatorio)."""
    motivo = serializers.CharField(required=False)


class PasoTareaSerializer(ModeloSerializer):
    class Meta:
        model = models.PasoTarea  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        # PER-05: la hora en que se marcó la pone la base (o la sincronización con la hora del celular)
        read_only_fields = SOLO_LECTURA + ('hecho_en',)
        extra_kwargs = {'hecho': {'required': False}}  # nace sin marcar


# personal.evidencia_tarea <-> JSON en /api/v1/personal/tareas/{id}/evidencias/
class EvidenciaTareaSerializer(ModeloSerializer):
    class Meta:
        model = models.EvidenciaTarea  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# personal.matriz_responsabilidad <-> JSON en /api/v1/personal/matrices-responsabilidad/
class MatrizResponsabilidadSerializer(ModeloSerializer):
    class Meta:
        model = models.MatrizResponsabilidad  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# personal.asignacion_equipo <-> JSON en /api/v1/personal/asignaciones-equipo/
class AsignacionEquipoSerializer(ModeloSerializer):
    entregado_en = serializers.DateTimeField(required=False)  # ACT-05: si no llega, la base pone ahora

    class Meta:
        model = models.AsignacionEquipo  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# personal.credencial_trabajo <-> JSON en /api/v1/personal/credenciales-trabajo/
class CredencialTrabajoSerializer(ModeloSerializer):
    class Meta:
        model = models.CredencialTrabajo  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# personal.jornada <-> JSON en /api/v1/personal/jornadas/
class JornadaSerializer(ModeloSerializer):
    class Meta:
        model = models.Jornada  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        # PER-09: las horas las calcula la base; la aprobación va por /aprobar/
        read_only_fields = SOLO_LECTURA + ('metodo_registro', 'horas', 'aprobada_por', 'aprobada_en')


# personal.area_responsabilidad <-> JSON en /api/v1/personal/areas-responsabilidad/
class AreaResponsabilidadSerializer(ModeloSerializer):
    class Meta:
        model = models.AreaResponsabilidad  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# personal.miembro_area <-> JSON en /api/v1/personal/miembros-area/
class MiembroAreaSerializer(ModeloSerializer):
    class Meta:
        model = models.MiembroArea  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# personal.patron_turno <-> JSON en /api/v1/personal/patrones-turno/
class PatronTurnoSerializer(ModeloSerializer):
    class Meta:
        model = models.PatronTurno  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# personal.patron_turno_detalle <-> JSON en /api/v1/personal/patrones-turno/{id}/dias/
class PatronTurnoDetalleSerializer(ModeloSerializer):
    class Meta:
        model = models.PatronTurnoDetalle  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# personal.cronograma <-> JSON en /api/v1/personal/cronogramas/
class CronogramaSerializer(ModeloSerializer):
    class Meta:
        model = models.Cronograma  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        # PER-07: se publica con /publicar/ (permiso personal.publicar_cronograma), no cambiando el estado por el CRUD
        read_only_fields = SOLO_LECTURA + ('estado', 'publicado_por', 'publicado_en')


# personal.asignacion_patron <-> JSON en /api/v1/personal/asignaciones-patron/
class AsignacionPatronSerializer(ModeloSerializer):
    class Meta:
        model = models.AsignacionPatron  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# personal.requerimiento_cobertura <-> JSON en /api/v1/personal/requerimientos-cobertura/
class RequerimientoCoberturaSerializer(ModeloSerializer):
    class Meta:
        model = models.RequerimientoCobertura  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# personal.disponibilidad <-> JSON en /api/v1/personal/disponibilidades/
class DisponibilidadSerializer(ModeloSerializer):
    class Meta:
        model = models.Disponibilidad  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario
