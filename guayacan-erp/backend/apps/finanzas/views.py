"""Vistas (endpoints CRUD) del esquema finanzas.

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
from rest_framework.fields import DateField
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from guayacan.permisos import EscribeConPermiso, SoloPersonas, requiere
from guayacan.vistas import VistaModelo

from . import models, serializers, services


# CRUD de finanzas.cuenta_contable en /api/v1/finanzas/cuentas-contable/
class CuentaContableViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'finanzas.configurar_plan'  # FIN-01: administrador y contador; 1a: desactivar = PATCH activa
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.CuentaContable.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.CuentaContableSerializer


# CRUD de finanzas.centro_costo en /api/v1/finanzas/centros-costo/
class CentroCostoViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'finanzas.configurar_plan'  # FIN-01
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.CentroCosto.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.CentroCostoSerializer


# CRUD de finanzas.comprobante en /api/v1/finanzas/comprobantes/
class ComprobanteViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.Comprobante.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.ComprobanteSerializer


class ContabilizarComprobante(APIView):
    """FIN-02 · POST /api/v1/finanzas/comprobantes/{id}/contabilizar/: el contador pasa el borrador cuadrado a contabilizado."""

    permission_classes = [IsAuthenticated, SoloPersonas, requiere('finanzas.contabilizar')]  # el asistente contable no contabiliza

    def post(self, request, id):
        comprobante = services.fin_02_contabilizar_comprobante(usuario=request.user, comprobante_id=id)
        return Response(serializers.ComprobanteSerializer(comprobante).data)


class AnularComprobante(APIView):
    """FIN-03 · POST /api/v1/finanzas/comprobantes/{id}/anular/ {motivo}: anula un contabilizado o descarta un borrador."""

    permission_classes = [IsAuthenticated, SoloPersonas, requiere('finanzas.anular_comprobante')]

    def post(self, request, id):
        datos = serializers.AnulacionSerializer(data=request.data)
        datos.is_valid(raise_exception=True)
        comprobante = services.fin_03_anular_comprobante_registrar_nota(usuario=request.user, comprobante_id=id, **datos.validated_data)
        return Response(serializers.ComprobanteSerializer(comprobante).data)


class EstadoResultados(APIView):
    """FIN-07 · GET /api/v1/finanzas/estado-resultados/?desde=&hasta=&centro=: costeo variable, total o por línea."""

    permission_classes = [IsAuthenticated, requiere('finanzas.ver_estados')]

    def get(self, request):
        datos = serializers.ResultadosParametros(data=request.query_params)
        datos.is_valid(raise_exception=True)
        return Response(services.fin_07_generar_estados_financieros(usuario=request.user, **datos.validated_data))


class Balance(APIView):
    """FIN-07 · GET /api/v1/finanzas/balance/?hasta=: activo = pasivo + patrimonio; 2a: si no cuadra, la diferencia."""

    permission_classes = [IsAuthenticated, requiere('finanzas.ver_estados')]

    def get(self, request):
        datos = serializers.BalanceParametros(data=request.query_params)
        datos.is_valid(raise_exception=True)
        return Response(services.balance_general(usuario=request.user, **datos.validated_data))


# CRUD de finanzas.movimiento_contable en /api/v1/finanzas/comprobantes/{id}/movimientos/
class MovimientoContableViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.MovimientoContable.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.MovimientoContableSerializer


class CerrarPeriodo(APIView):
    """FIN-04 · POST /api/v1/finanzas/periodos-contable/{id}/cerrar/: cierra el mes y congela sus estados financieros."""

    permission_classes = [IsAuthenticated, SoloPersonas, requiere('finanzas.cerrar_periodo')]

    def post(self, request, id):
        return Response(serializers.PeriodoContableSerializer(services.fin_04_cerrar_periodo_contable(usuario=request.user, periodo_id=id)).data)


# CRUD de finanzas.periodo_contable en /api/v1/finanzas/periodos-contable/
class PeriodoContableViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.PeriodoContable.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.PeriodoContableSerializer


# CRUD de finanzas.clasificacion_costo en /api/v1/finanzas/clasificaciones-costo/
class ClasificacionCostoViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.ClasificacionCosto.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.ClasificacionCostoSerializer


# CRUD de finanzas.actividad_costo en /api/v1/finanzas/actividades-costo/
class ActividadCostoViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.ActividadCosto.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.ActividadCostoSerializer


# CRUD de finanzas.asignacion_costo en /api/v1/finanzas/asignaciones-costo/
class AsignacionCostoViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.AsignacionCosto.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.AsignacionCostoSerializer


# CRUD de finanzas.costo_estandar en /api/v1/finanzas/costos-estandar/
class CostoEstandarViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.CostoEstandar.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.CostoEstandarSerializer


# CRUD de finanzas.presupuesto en /api/v1/finanzas/presupuestos/
class PresupuestoViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.Presupuesto.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.PresupuestoSerializer


# CRUD de finanzas.premisa_presupuesto en /api/v1/finanzas/premisas-presupuesto/
class PremisaPresupuestoViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.PremisaPresupuesto.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.PremisaPresupuestoSerializer


# CRUD de finanzas.presupuesto_detalle en /api/v1/finanzas/presupuestos/{id}/detalles/
class PresupuestoDetalleViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.PresupuestoDetalle.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.PresupuestoDetalleSerializer


# CRUD de finanzas.estado_financiero en /api/v1/finanzas/estados-financiero/
class EstadoFinancieroViewSet(VistaModelo):
    # Solo lectura: la congela el cierre del periodo (FIN-04)
    http_method_names = ['get', 'head', 'options']
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.EstadoFinanciero.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.EstadoFinancieroSerializer


# CRUD de finanzas.indicador en /api/v1/finanzas/indicadores/
class IndicadorViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.Indicador.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.IndicadorSerializer


# CRUD de finanzas.valor_indicador en /api/v1/finanzas/valores-indicador/
class ValorIndicadorViewSet(VistaModelo):
    # Solo lectura: la calcula /indicadores/calcular/ (FIN-08)
    http_method_names = ['get', 'head', 'options']
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.ValorIndicador.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.ValorIndicadorSerializer

    def get_queryset(self):
        """FIN-08 · el tablero de un periodo: ?hasta= (y ?desde= si hay varios periodos con el mismo fin)."""
        qs = super().get_queryset()
        fecha = DateField()  # una fecha mal escrita da 400, no 500
        return qs.filter(**{k: fecha.to_internal_value(v) for k, v in self.request.query_params.items() if k in ('desde', 'hasta')})


class CalcularIndicadores(APIView):
    """FIN-08 · POST /api/v1/finanzas/indicadores/calcular/ {desde, hasta}: calcula (o recalcula) y devuelve el tablero."""
    permission_classes = [IsAuthenticated, requiere('finanzas.calcular_indicadores')]

    def post(self, request):
        datos = serializers.PeriodoParametros(data=request.data)
        datos.is_valid(raise_exception=True)
        valores = services.fin_08_calcular_indicadores_consultar_tablero(usuario=request.user, **datos.validated_data)
        return Response(serializers.ValorIndicadorSerializer(valores, many=True).data)


# CRUD de finanzas.anticipo_proveedor en /api/v1/finanzas/anticipos-proveedor/
class AnticipoProveedorViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.AnticipoProveedor.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.AnticipoProveedorSerializer


# CRUD de finanzas.aplicacion_anticipo en /api/v1/finanzas/aplicaciones-anticipo/
class AplicacionAnticipoViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.AplicacionAnticipo.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.AplicacionAnticipoSerializer


# CRUD de finanzas.reporte_indicadores en /api/v1/finanzas/reportes-indicadores/
class ReporteIndicadoresViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.ReporteIndicadores.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.ReporteIndicadoresSerializer
