"""Vistas (endpoints CRUD) del esquema inventario.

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
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from guayacan.permisos import EscribeConPermiso, SoloPersonas, requiere, tiene_permiso
from guayacan.vistas import VistaModelo

from . import models, serializers, services


# CRUD de inventario.unidad_medida en /api/v1/inventario/unidades-medida/
class UnidadMedidaViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'inventario.gestionar_catalogo_compartido'  # INV-01
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.UnidadMedida.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.UnidadMedidaSerializer


# CRUD de inventario.categoria_producto en /api/v1/inventario/categorias-producto/
class CategoriaProductoViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'inventario.gestionar_catalogo_compartido'  # INV-01
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.CategoriaProducto.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.CategoriaProductoSerializer


# CRUD de inventario.producto en /api/v1/inventario/productos/
class ProductoViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'inventario.gestionar_catalogo'  # INV-01
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.Producto.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.ProductoSerializer


# CRUD de inventario.bodega en /api/v1/inventario/bodegas/
class BodegaViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'inventario.gestionar_catalogo'  # INV-01
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.Bodega.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.BodegaSerializer


# CRUD de inventario.lote_inventario en /api/v1/inventario/lotes-inventario/
class LoteInventarioViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'inventario.recibir_lote'  # INV-02
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.LoteInventario.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.LoteInventarioSerializer

    def perform_create(self, serializer):
        serializer.instance = services.inv_02_recibir_lote_bodega_etiquetarlo(usuario=self.request.user, **serializer.validated_data)


# CRUD de inventario.movimiento_inventario en /api/v1/inventario/movimientos-inventario/
class MovimientoInventarioViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'inventario.registrar_movimiento'  # INV-04
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.MovimientoInventario.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.MovimientoInventarioSerializer

    def perform_create(self, serializer):
        # INV-04: un ajuste cambia el saldo sin causa física; solo administrador y encargado
        if serializer.validated_data['tipo'].startswith('ajuste') and not tiene_permiso(self.request.user.pk, 'inventario.ajustar_inventario'):
            raise PermissionDenied('Necesita el permiso inventario.ajustar_inventario')
        serializer.instance = services.inv_04_registrar_merma_ajuste_traslado(usuario=self.request.user, **serializer.validated_data)


class TrasladarLote(APIView):
    """INV-04 · POST /api/v1/inventario/lotes-inventario/{id}/trasladar/ {bodega}: el lote completo cambia de bodega."""
    permission_classes = [IsAuthenticated, SoloPersonas, requiere('inventario.registrar_movimiento')]

    def post(self, request, id):
        get_object_or_404(models.LoteInventario, pk=id)
        datos = serializers.TrasladoParametros(data=request.data)
        datos.is_valid(raise_exception=True)
        lote = services.trasladar_lote(usuario=request.user, lote_id=id, **datos.validated_data)
        return Response(serializers.LoteInventarioSerializer(lote).data)


# CRUD de inventario.etiqueta en /api/v1/inventario/etiquetas/
class EtiquetaViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'inventario.recibir_lote'  # INV-02: marcar impresa (4a) o anular
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.Etiqueta.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.EtiquetaSerializer


# CRUD de inventario.lectura_codigo en /api/v1/inventario/lecturas-codigo/
class LecturaCodigoViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.LecturaCodigo.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.LecturaCodigoSerializer

    def perform_create(self, serializer):
        serializer.instance = services.inv_03_escanear_codigo_pesar_bascula(usuario=self.request.user, **serializer.validated_data)


# CRUD de inventario.pesaje en /api/v1/inventario/pesajes/
class PesajeViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.Pesaje.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.PesajeSerializer

    def perform_create(self, serializer):
        serializer.instance = services.inv_03_escanear_codigo_pesar_bascula(usuario=self.request.user, **serializer.validated_data)


# CRUD de inventario.conteo_fisico en /api/v1/inventario/conteos/
class ConteoFisicoViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'inventario.registrar_movimiento'  # INV-05: abrir y contar
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.ConteoFisico.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.ConteoFisicoSerializer

    def perform_create(self, serializer):
        serializer.instance = services.inv_05_hacer_conteo_fisico(usuario=self.request.user, **serializer.validated_data)


class CerrarConteo(APIView):
    """INV-05 · POST /api/v1/inventario/conteos/{id}/cerrar/: cierra el conteo y devuelve las diferencias."""
    permission_classes = [IsAuthenticated, requiere('inventario.registrar_movimiento')]

    def post(self, request, id):
        conteo = services.cerrar_conteo(conteo=get_object_or_404(models.ConteoFisico, pk=id))
        return Response(serializers.ConteoFisicoSerializer(conteo).data)


class AjustarConteo(APIView):
    """INV-05 · POST /api/v1/inventario/conteos/{id}/ajustar/: el encargado aprueba los ajustes de un conteo cerrado."""
    permission_classes = [IsAuthenticated, SoloPersonas, requiere('inventario.ajustar_inventario')]

    def post(self, request, id):
        conteo = services.ajustar_conteo(conteo=get_object_or_404(models.ConteoFisico, pk=id))
        return Response(serializers.ConteoFisicoSerializer(conteo).data)


# CRUD de inventario.conteo_detalle en /api/v1/inventario/conteos/{id}/detalles/
class ConteoDetalleViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'inventario.registrar_movimiento'  # INV-05 paso 2: contar
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.ConteoDetalle.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.ConteoDetalleSerializer

    def perform_create(self, serializer):
        get_object_or_404(models.ConteoFisico, pk=self.kwargs['padre'])
        serializer.instance = services.contar_lote(conteo_id=self.kwargs['padre'], **serializer.validated_data)


# CRUD de inventario.vehiculo en /api/v1/inventario/vehiculos/
class VehiculoViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.Vehiculo.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.VehiculoSerializer


# CRUD de inventario.excursion_temperatura en /api/v1/inventario/excursiones-temperatura/
class ExcursionTemperaturaViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.ExcursionTemperatura.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.ExcursionTemperaturaSerializer


# CRUD de inventario.bloqueo_lote en /api/v1/inventario/bloqueos-lote/
class BloqueoLoteViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'inventario.decidir_bloqueo'  # INV-07: bloquear a mano o decidir
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.BloqueoLote.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.BloqueoLoteSerializer


class DecidirBloqueo(APIView):
    """INV-07 · POST /api/v1/inventario/bloqueos-lote/{id}/decidir/ {decision, observacion}: liberar o descartar."""
    permission_classes = [IsAuthenticated, SoloPersonas, requiere('inventario.decidir_bloqueo')]

    def post(self, request, id):
        bloqueo = get_object_or_404(models.BloqueoLote, pk=id)
        datos = serializers.DecisionBloqueo(data=request.data)
        datos.is_valid(raise_exception=True)
        bloqueo = services.inv_07_vigilar_cadena_frio_decidir_sobre(usuario=request.user, bloqueo=bloqueo, **datos.validated_data)
        return Response(serializers.BloqueoLoteSerializer(bloqueo).data)


class AlertasVencimiento(APIView):
    """INV-06 · GET /api/v1/inventario/alertas-vencimiento/?semaforo=: semáforo y precio de liquidación de los perecederos."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        datos = serializers.AlertasParametros(data=request.query_params)
        datos.is_valid(raise_exception=True)
        return Response(services.inv_06_vigilar_vencimientos_liquidar(usuario=request.user, **datos.validated_data))
