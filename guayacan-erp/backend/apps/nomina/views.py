"""Vistas (endpoints CRUD) del esquema nomina.

QUÉ HACE UNA VISTA
Recibe la petición HTTP, usa el serializer para validar o convertir los datos y responde. Cada clase de abajo
es un «ViewSet»: una sola clase atiende varias rutas de la misma tabla.

QUÉ OPERACIONES OFRECE (heredadas de guayacan.vistas.VistaModelo)
  GET    /recurso/        lista paginada (50 por página; ?pagina=2&tamano=100)
  GET    /recurso/{id}/   detalle de un registro
  POST   /recurso/        crear
  PUT o PATCH /recurso/{id}/   modificar todo o una parte
  No hay DELETE: en GuayacanERP los registros se desactivan, se anulan o se cierran, no se borran.

La seguridad no se programa aquí: el middleware fija la finca y el usuario, y PostgreSQL solo deja ver y
cambiar lo de esa finca. Las acciones de los casos de uso (aprobar, confirmar, liquidar...) están en urls.py.
Generado por docs/uml/fuentes/gen_apps.py."""
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from guayacan.permisos import EscribeConPermiso, SoloPersonas, requiere
from guayacan.vistas import VistaModelo

from . import models, serializers, services


# CRUD de nomina.concepto_nomina en /api/v1/nomina/conceptos-nomina/
class ConceptoNominaViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'nomina.configurar'  # NOM-01
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.ConceptoNomina.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.ConceptoNominaSerializer


# CRUD de nomina.periodo_nomina en /api/v1/nomina/periodos-nomina/
class PeriodoNominaViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'nomina.preparar'  # NOM-02: abrir el periodo
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.PeriodoNomina.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.PeriodoNominaSerializer


# CRUD de nomina.novedad en /api/v1/nomina/novedades/
class NovedadViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'nomina.preparar'  # NOM-03
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.Novedad.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.NovedadSerializer

    def perform_create(self, serializer):
        serializer.save(origen='manual')  # NOM-03: lo demás lo crea la prenómina
        serializer.instance.refresh_from_db()


# CRUD de nomina.liquidacion en /api/v1/nomina/liquidaciones/
class LiquidacionViewSet(VistaModelo):
    # Solo lectura: la calcula nomina.liquidar (NOM-04)
    http_method_names = ['get', 'head', 'options']
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.Liquidacion.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.LiquidacionSerializer


# CRUD de nomina.liquidacion_detalle en /api/v1/nomina/liquidaciones/{id}/detalles/
class LiquidacionDetalleViewSet(VistaModelo):
    # Solo lectura: la calcula nomina.liquidar (NOM-04)
    http_method_names = ['get', 'head', 'options']
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.LiquidacionDetalle.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.LiquidacionDetalleSerializer


# CRUD de nomina.provision_prestacion en /api/v1/nomina/provisiones-prestacion/
class ProvisionPrestacionViewSet(VistaModelo):
    # Solo lectura: la calcula nomina.liquidar (NOM-04)
    http_method_names = ['get', 'head', 'options']
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.ProvisionPrestacion.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.ProvisionPrestacionSerializer


# CRUD de nomina.documento_nomina_electronica en /api/v1/nomina/documentos-nomina-electronica/
class DocumentoNominaElectronicaViewSet(VistaModelo):
    http_method_names = ['get', 'head', 'options']  # NOM-08: los documentos solo nacen al transmitir el periodo
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.DocumentoNominaElectronica.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.DocumentoNominaElectronicaSerializer


# CRUD de nomina.planilla_pila en /api/v1/nomina/planillas-pila/
class PlanillaPilaViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'nomina.exportar'  # NOM-07 paso 2: el contador anota el número de planilla y el pago
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.PlanillaPila.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.PlanillaPilaSerializer


# CRUD de nomina.pago_nomina en /api/v1/nomina/pagos-nomina/
class PagoNominaViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'nomina.preparar_pago'  # NOM-06: solo el contador prepara
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.PagoNomina.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.PagoNominaSerializer

    def perform_create(self, serializer):
        serializer.save(preparado_por_id=self.request.user.id)  # NOM-06: prepara quien llama
        serializer.instance.refresh_from_db()


# CRUD de nomina.exportacion_nomina en /api/v1/nomina/exportaciones-nomina/
class ExportacionNominaViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'nomina.exportar'  # NOM-07: las filas las crea la descarga
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.ExportacionNomina.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.ExportacionNominaSerializer


class Prenomina(APIView):
    """NOM-02 · POST /api/v1/nomina/periodos/{id}/prenomina/: reúne salarios, auxilios, jornales y destajo del periodo."""
    permission_classes = [IsAuthenticated, SoloPersonas, requiere('nomina.preparar')]

    def post(self, request, id):
        periodo, nuevas = services.nom_02_preparar_prenomina(usuario=request.user, periodo=get_object_or_404(models.PeriodoNomina, pk=id))
        return Response({**serializers.PeriodoNominaSerializer(periodo).data, 'novedades_nuevas': nuevas})


class Liquidar(APIView):
    """NOM-04 · POST /api/v1/nomina/periodos/{id}/liquidar/: liquida la prenómina y deja la causación en borrador."""
    permission_classes = [IsAuthenticated, SoloPersonas, requiere('nomina.liquidar')]

    def post(self, request, id):
        periodo, n = services.nom_04_liquidar_nomina(usuario=request.user, periodo=get_object_or_404(models.PeriodoNomina, pk=id))
        return Response({**serializers.PeriodoNominaSerializer(periodo).data, 'liquidaciones': n})


class Cerrar(APIView):
    """NOM-05 · POST /api/v1/nomina/periodos/{id}/cerrar/: cierra el periodo; aprueba quien contabilizó la causación."""
    permission_classes = [IsAuthenticated, SoloPersonas, requiere('nomina.cerrar')]

    def post(self, request, id):
        periodo = services.nom_05_cerrar_periodo_nomina(usuario=request.user, periodo=get_object_or_404(models.PeriodoNomina, pk=id))
        return Response(serializers.PeriodoNominaSerializer(periodo).data)


class AprobarPago(APIView):
    """NOM-06 · POST /api/v1/nomina/pagos-nomina/{id}/aprobar/ (nomina.aprobar_pago) y .../segunda-aprobacion/
    (nomina.segunda_aprobacion): cada firma tiene su permiso, para que nadie dé las dos."""
    segunda = False
    permission_classes = [IsAuthenticated, SoloPersonas, requiere('nomina.aprobar_pago')]

    def post(self, request, id):
        pago = services.nom_06_aprobar_pago(usuario=request.user, pago_id=id, segunda=self.segunda)
        return Response(serializers.PagoNominaSerializer(pago).data)


class SegundaAprobacionPago(AprobarPago):
    segunda = True
    permission_classes = [IsAuthenticated, SoloPersonas, requiere('nomina.segunda_aprobacion')]


class Pila(APIView):
    """NOM-07 · GET /api/v1/nomina/periodos/{id}/pila/: resumen de aportes en CSV (PILA_<codigo>.csv)."""
    permission_classes = [IsAuthenticated, SoloPersonas, requiere('nomina.exportar')]

    def formato(self, request):
        return 'pila'

    def get(self, request, id):
        periodo = get_object_or_404(models.PeriodoNomina, pk=id)
        nombre, tipo, contenido = services.nom_07_generar_pila_exportar_contador(
            usuario=request.user, periodo=periodo, formato=self.formato(request), ruta=request.get_full_path())
        return HttpResponse(contenido, content_type=tipo, headers={'Content-Disposition': f'attachment; filename="{nombre}"'})


class Exportar(Pila):
    """NOM-07 · GET /api/v1/nomina/periodos/{id}/exportar/?formato=csv|excel: líneas de la liquidación del periodo."""

    def formato(self, request):
        formato = request.query_params.get('formato', 'csv')
        if formato in ('siigo', 'world_office', 'helisa', 'otro'):
            raise ValidationError({'formato': f'El formato {formato} aún no está disponible: use csv o excel'})
        if formato not in ('csv', 'excel'):
            raise ValidationError({'formato': 'Formato desconocido: use csv o excel'})
        return formato


class Transmitir(APIView):
    """NOM-08 · POST /api/v1/nomina/periodos/{id}/transmitir/: envía a la DIAN los documentos de las liquidaciones pagadas."""
    permission_classes = [IsAuthenticated, SoloPersonas, requiere('nomina.transmitir')]

    def post(self, request, id):
        documentos = services.nom_08_transmitir_nomina_electronica(usuario=request.user, periodo=get_object_or_404(models.PeriodoNomina, pk=id))
        return Response(serializers.DocumentoNominaElectronicaSerializer(documentos, many=True).data)


class PagarPago(APIView):
    """NOM-06 · POST /api/v1/nomina/pagos-nomina/{id}/pagar/ {referencia}: el contador registra la transferencia hecha."""
    permission_classes = [IsAuthenticated, SoloPersonas, requiere('nomina.preparar_pago')]

    def post(self, request, id):
        referencia = (request.data.get('referencia') or '').strip()
        if not referencia or len(referencia) > 80:
            raise ValidationError({'referencia': 'La referencia del pago es obligatoria (hasta 80 caracteres)'})
        pago = services.nom_06_registrar_pago(usuario=request.user, pago_id=id, referencia=referencia)
        return Response(serializers.PagoNominaSerializer(pago).data)
