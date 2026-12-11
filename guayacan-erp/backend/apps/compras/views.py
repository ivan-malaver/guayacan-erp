"""Vistas (endpoints CRUD) del esquema compras.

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
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from guayacan.permisos import EscribeConPermiso, SoloPersonas, requiere
from guayacan.vistas import VistaModelo

from . import models, serializers, services


# CRUD de compras.orden_compra en /api/v1/compras/ordenes-compra/
class OrdenCompraViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'compras.crear_orden'  # CMP-02 paso 1
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.OrdenCompra.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.OrdenCompraSerializer


# CRUD de compras.orden_compra_detalle en /api/v1/compras/ordenes-compra/{id}/lineas/
class OrdenCompraDetalleViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'compras.crear_orden'  # CMP-02 paso 1: líneas del borrador
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.OrdenCompraDetalle.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.OrdenCompraDetalleSerializer


# CRUD de compras.cotizacion_proveedor en /api/v1/compras/cotizaciones-proveedor/
class CotizacionProveedorViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'compras.registrar_precios'  # CMP-01
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.CotizacionProveedor.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.CotizacionProveedorSerializer


# CRUD de compras.precio_mercado en /api/v1/compras/precios-mercado/
class PrecioMercadoViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'compras.registrar_precios'  # CMP-01
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.PrecioMercado.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.PrecioMercadoSerializer


# CRUD de compras.documento_soporte en /api/v1/compras/documentos-soporte/
class DocumentoSoporteViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'compras.emitir_documento_soporte'  # CMP-04 paso 1
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.DocumentoSoporte.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.DocumentoSoporteSerializer


class ComparacionPrecios(APIView):
    """CMP-01 · GET /api/v1/compras/comparacion-precios/?producto=: mejor cotización vigente frente al precio de mercado."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        datos = serializers.ComparacionParametros(data=request.query_params)
        datos.is_valid(raise_exception=True)
        return Response(services.cmp_01_registrar_cotizaciones_precios_mercado(usuario=request.user, **datos.validated_data))


class AprobarOrden(APIView):
    """CMP-02 · POST /api/v1/compras/ordenes-compra/{id}/aprobar/: aprueba el borrador y avisa para enviarlo al proveedor."""
    permission_classes = [IsAuthenticated, SoloPersonas, requiere('compras.aprobar_orden')]

    def post(self, request, id):
        orden = services.cmp_02_crear_aprobar_orden_compra(usuario=request.user, orden=get_object_or_404(models.OrdenCompra, pk=id))
        return Response(serializers.OrdenCompraSerializer(orden).data)


class AnularOrden(APIView):
    """CMP-02 2a · POST /api/v1/compras/ordenes-compra/{id}/anular/ {motivo}."""
    permission_classes = [IsAuthenticated, SoloPersonas, requiere('compras.aprobar_orden')]

    def post(self, request, id):
        datos = serializers.Motivo(data=request.data)
        datos.is_valid(raise_exception=True)
        orden = services.anular_orden(orden=get_object_or_404(models.OrdenCompra, pk=id), **datos.validated_data)
        return Response(serializers.OrdenCompraSerializer(orden).data)


class RecibirOrden(APIView):
    """CMP-03 · POST /api/v1/compras/ordenes-compra/{id}/recibir/ {lineas}: lo que llegó crea lotes; lo malo se rechaza."""
    permission_classes = [IsAuthenticated, requiere('compras.recibir_compra')]

    def post(self, request, id):
        datos = serializers.Recepcion(data=request.data)
        datos.is_valid(raise_exception=True)
        orden, lotes = services.cmp_03_recibir_compra_bodega(usuario=request.user, orden=get_object_or_404(models.OrdenCompra, pk=id),
                                                             **datos.validated_data)
        return Response({**serializers.OrdenCompraSerializer(orden).data, 'lotes': lotes})


class TransmitirDocumentoSoporte(APIView):
    """CMP-04 · POST /api/v1/compras/documentos-soporte/{id}/transmitir/: lo envía a la DIAN (o lo reenvía tras un rechazo)."""
    permission_classes = [IsAuthenticated, SoloPersonas, requiere('compras.emitir_documento_soporte')]

    def post(self, request, id):
        documento = services.cmp_04_emitir_documento_soporte_electronico(
            usuario=request.user, documento=get_object_or_404(models.DocumentoSoporte, pk=id))
        return Response(serializers.DocumentoSoporteSerializer(documento).data)
