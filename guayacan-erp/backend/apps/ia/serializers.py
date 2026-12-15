"""Serializers del esquema ia: convierten los modelos en JSON y el JSON recibido en datos validados.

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


# ia.agente <-> JSON en /api/v1/ia/agentes/
class AgenteSerializer(ModeloSerializer):
    class Meta:
        model = models.Agente  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# ia.herramienta <-> JSON en /api/v1/ia/herramientas/
class HerramientaSerializer(ModeloSerializer):
    class Meta:
        model = models.Herramienta  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# ia.agente_herramienta <-> JSON en /api/v1/ia/agentes/{id}/herramientas/
class AgenteHerramientaSerializer(ModeloSerializer):
    class Meta:
        model = models.AgenteHerramienta  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA + ('agente',)  # el agente llega en la ruta /agentes/{id}/herramientas/


# ia.solicitud_aprobacion <-> JSON en /api/v1/ia/solicitudes-aprobacion/
class SolicitudAprobacionSerializer(ModeloSerializer):
    class Meta:
        model = models.SolicitudAprobacion  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        # IA-02: la decisión va por /aprobar/ y /rechazar/; quién y cuándo lo pone la base
        read_only_fields = SOLO_LECTURA + ('estado', 'resuelto_por', 'resuelto_en', 'motivo')


class AprobarSolicitudSerializer(serializers.Serializer):
    """IA-02 paso 3: aprobar tal cual, o con la carga editada; el comentario queda como motivo."""
    carga = serializers.JSONField(required=False)
    comentario = serializers.CharField(required=False, allow_blank=True)


class RechazarSolicitudSerializer(serializers.Serializer):
    motivo = serializers.CharField(required=False, allow_blank=True)  # la base lo exige (422) para enseñar al agente


# ia.documento_conocimiento <-> JSON en /api/v1/ia/documentos-conocimiento/
class DocumentoConocimientoSerializer(ModeloSerializer):
    class Meta:
        model = models.DocumentoConocimiento  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# ia.fragmento_conocimiento <-> JSON en /api/v1/ia/fragmentos-conocimiento/
class FragmentoConocimientoSerializer(ModeloSerializer):
    class Meta:
        model = models.FragmentoConocimiento  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# ia.recomendacion <-> JSON en /api/v1/ia/recomendaciones/
class RecomendacionSerializer(ModeloSerializer):
    class Meta:
        model = models.Recomendacion  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        # IA-04: la decisión y el cierre van por /decidir/ y /cerrar/
        read_only_fields = SOLO_LECTURA + ('estado', 'resultado', 'motivo_descarte', 'tarea', 'decidida_por', 'decidida_en')


class DecidirRecomendacionSerializer(serializers.Serializer):
    decision = serializers.ChoiceField(['aceptar', 'descartar'])
    motivo = serializers.CharField(required=False, allow_blank=True)  # la base lo exige al descartar (422)


class CerrarRecomendacionSerializer(serializers.Serializer):
    resultado = serializers.CharField(required=False, allow_blank=True)  # la base lo exige (422)


# ia.evaluacion_respuesta <-> JSON en /api/v1/ia/evaluaciones-respuesta/
class EvaluacionRespuestaSerializer(ModeloSerializer):
    class Meta:
        model = models.EvaluacionRespuesta  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA + ('origen',)  # IA-05: lo decide el servidor según quién califica


# ia.consumo_ia <-> JSON en /api/v1/ia/consumos/
class ConsumoIaSerializer(ModeloSerializer):
    class Meta:
        model = models.ConsumoIa  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# ia.regla_conversacion <-> JSON en /api/v1/ia/reglas-conversacion/
class ReglaConversacionSerializer(ModeloSerializer):
    class Meta:
        model = models.ReglaConversacion  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# ia.escalamiento <-> JSON en /api/v1/ia/escalamientos/
class EscalamientoSerializer(ModeloSerializer):
    class Meta:
        model = models.Escalamiento  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# ia.modelo_pronostico <-> JSON en /api/v1/ia/modelos-pronostico/
class ModeloPronosticoSerializer(ModeloSerializer):
    class Meta:
        model = models.ModeloPronostico  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# ia.pronostico_demanda <-> JSON en /api/v1/ia/pronosticos-demanda/
class PronosticoDemandaSerializer(ModeloSerializer):
    class Meta:
        model = models.PronosticoDemanda  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# ia.diagnostico_imagen <-> JSON en /api/v1/ia/diagnosticos-imagen/
class DiagnosticoImagenSerializer(ModeloSerializer):
    class Meta:
        model = models.DiagnosticoImagen  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# ia.escenario <-> JSON en /api/v1/ia/escenarios/
class EscenarioSerializer(ModeloSerializer):
    class Meta:
        model = models.Escenario  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# ia.decision <-> JSON en /api/v1/ia/decisiones/
class DecisionSerializer(ModeloSerializer):
    class Meta:
        model = models.Decision  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario
