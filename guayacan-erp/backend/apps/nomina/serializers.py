"""Serializers del esquema nomina: convierten los modelos en JSON y el JSON recibido en datos validados.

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


# nomina.concepto_nomina <-> JSON en /api/v1/nomina/conceptos-nomina/
class ConceptoNominaSerializer(ModeloSerializer):
    class Meta:
        model = models.ConceptoNomina  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# nomina.periodo_nomina <-> JSON en /api/v1/nomina/periodos-nomina/
class PeriodoNominaSerializer(ModeloSerializer):
    class Meta:
        model = models.PeriodoNomina  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        # el estado y quién lo preparó, cerró y aprobó los ponen sus acciones (NOM-02, 04 y 05)
        read_only_fields = SOLO_LECTURA + ('estado', 'preparado_por', 'cerrado_por', 'aprobado_por', 'cerrado_en', 'comprobante')


# nomina.novedad <-> JSON en /api/v1/nomina/novedades/
class NovedadSerializer(ModeloSerializer):
    valor = serializers.DecimalField(max_digits=14, decimal_places=2, required=False)  # NOM-03: si no llega, cantidad x unitario

    class Meta:
        model = models.Novedad  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        # NOM-03: por la API solo entran novedades manuales; las de contrato, tareas y jornadas las crea la prenómina
        read_only_fields = SOLO_LECTURA + ('origen', 'tarea', 'jornada', 'ausencia')


# nomina.liquidacion <-> JSON en /api/v1/nomina/liquidaciones/
class LiquidacionSerializer(ModeloSerializer):
    class Meta:
        model = models.Liquidacion  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# nomina.liquidacion_detalle <-> JSON en /api/v1/nomina/liquidaciones/{id}/detalles/
class LiquidacionDetalleSerializer(ModeloSerializer):
    class Meta:
        model = models.LiquidacionDetalle  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# nomina.provision_prestacion <-> JSON en /api/v1/nomina/provisiones-prestacion/
class ProvisionPrestacionSerializer(ModeloSerializer):
    class Meta:
        model = models.ProvisionPrestacion  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# nomina.documento_nomina_electronica <-> JSON en /api/v1/nomina/documentos-nomina-electronica/
class DocumentoNominaElectronicaSerializer(ModeloSerializer):
    class Meta:
        model = models.DocumentoNominaElectronica  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# nomina.planilla_pila <-> JSON en /api/v1/nomina/planillas-pila/
class PlanillaPilaSerializer(ModeloSerializer):
    class Meta:
        model = models.PlanillaPila  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario


# nomina.pago_nomina <-> JSON en /api/v1/nomina/pagos-nomina/
class PagoNominaSerializer(ModeloSerializer):
    class Meta:
        model = models.PagoNomina  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        # NOM-06: quien prepara es quien llama; aprobar, segunda aprobación y pagar son acciones aparte
        read_only_fields = SOLO_LECTURA + ('preparado_por', 'aprobado_por', 'segunda_aprobacion_por', 'pagado_en', 'referencia')


# nomina.exportacion_nomina <-> JSON en /api/v1/nomina/exportaciones-nomina/
class ExportacionNominaSerializer(ModeloSerializer):
    class Meta:
        model = models.ExportacionNomina  # tabla que representa
        fields = '__all__'  # expone todas sus columnas
        read_only_fields = SOLO_LECTURA  # las que pone la base no se aceptan del usuario
