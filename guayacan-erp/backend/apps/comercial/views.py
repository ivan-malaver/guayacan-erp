"""Vistas (endpoints CRUD) del esquema comercial.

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
from rest_framework import status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.permissions import SAFE_METHODS, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.adopcion.views import LimitePublico
from guayacan.contexto import Contexto, fijar
from guayacan.permisos import SoloPersonas, requiere
from guayacan.vistas import VistaModelo

from . import models, serializers, services


class EscribeConPermiso:
    """Todos consultan; crear o cambiar exige permiso_escritura y una persona (VTA-01 precios, VTA-12 retiros)."""

    permiso_escritura = None

    def get_permissions(self):
        if self.request.method in SAFE_METHODS:
            return super().get_permissions()
        return [IsAuthenticated(), SoloPersonas(), requiere(self.permiso_escritura)()]


# CRUD de comercial.lista_precios en /api/v1/comercial/listas-precios/
class ListaPreciosViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'comercial.gestionar_precios'
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.ListaPrecios.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.ListaPreciosSerializer


# CRUD de comercial.precio_producto en /api/v1/comercial/precios-producto/
class PrecioProductoViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'comercial.gestionar_precios'
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.PrecioProducto.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.PrecioProductoSerializer

    def perform_create(self, serializer):
        serializer.instance = services.vta_01_gestionar_listas_precios_vigencia(usuario=self.request.user, **serializer.validated_data)

    def perform_update(self, serializer):
        raise ValidationError({'precio_unitario': 'Un precio nunca se edita: cree uno nuevo y el vigente se cierra solo'})


# CRUD de comercial.propuesta_precio en /api/v1/comercial/propuestas-precio/
class PropuestaPrecioViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.PropuestaPrecio.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.PropuestaPrecioSerializer


class AprobarPropuestaPrecio(APIView):
    """VTA-02 · POST /api/v1/comercial/propuestas-precio/{id}/aprobar/ {comentario?}: la base aplica el precio nuevo."""

    permission_classes = [IsAuthenticated, SoloPersonas, requiere('comercial.aprobar_precio')]  # la IA propone, una persona decide

    def post(self, request, id):
        propuesta = services.vta_02_proponer_aprobar_cambio_precio(usuario=request.user, propuesta_id=id,
                                                                   comentario=request.data.get('comentario', ''))
        return Response(serializers.PropuestaPrecioSerializer(propuesta).data)


class RechazarPropuestaPrecio(APIView):
    """VTA-02 3a · POST /api/v1/comercial/propuestas-precio/{id}/rechazar/ {motivo}: el motivo le llega al agente."""

    permission_classes = [IsAuthenticated, SoloPersonas, requiere('comercial.aprobar_precio')]

    def post(self, request, id):
        datos = serializers.ReversoSerializer(data=request.data)
        datos.is_valid(raise_exception=True)
        propuesta = services.rechazar_propuesta_precio(usuario=request.user, propuesta_id=id, **datos.validated_data)
        return Response(serializers.PropuestaPrecioSerializer(propuesta).data)


# CRUD de comercial.pedido en /api/v1/comercial/pedidos/
class PedidoViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.Pedido.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.PedidoSerializer

    def perform_create(self, serializer):
        serializer.instance = services.crear_pedido(usuario=self.request.user, **serializer.validated_data)

    def perform_update(self, serializer):
        serializer.instance = services.actualizar_pedido(usuario=self.request.user, pedido_id=serializer.instance.pk,
                                                         **serializer.validated_data)


# CRUD de comercial.pedido_detalle en /api/v1/comercial/pedidos/{id}/lineas/
class PedidoDetalleViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.PedidoDetalle.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.PedidoDetalleSerializer

    def perform_create(self, serializer):
        serializer.instance = services.guardar_linea(usuario=self.request.user, pedido_id=self.kwargs['padre'],
                                                     **serializer.validated_data)

    def perform_update(self, serializer):
        serializer.instance = services.guardar_linea(usuario=self.request.user, pedido_id=self.kwargs['padre'],
                                                     linea=serializer.instance, **serializer.validated_data)


class ConfirmarPedido(APIView):
    """VTA-03 · POST /api/v1/comercial/pedidos/{id}/confirmar/: un vendedor o el administrador confirma el borrador."""

    permission_classes = [IsAuthenticated, SoloPersonas, requiere('comercial.confirmar_pedido')]

    def post(self, request, id):
        return Response(serializers.PedidoSerializer(services.vta_03_tomar_confirmar_pedido(usuario=request.user, pedido_id=id)).data)


class CancelarPedido(APIView):
    """VTA-03 5a · POST /api/v1/comercial/pedidos/{id}/cancelar/: libera las reservas si aún no salió de la finca."""

    permission_classes = [IsAuthenticated, SoloPersonas, requiere('comercial.confirmar_pedido')]

    def post(self, request, id):
        return Response(serializers.PedidoSerializer(services.cancelar_pedido(usuario=request.user, pedido_id=id)).data)


class DespacharPedido(APIView):
    """VTA-05 · POST /api/v1/comercial/pedidos/{id}/despachar/ {lotes, responsable, vehiculo}: sale lo reservado.

    Responde con el pedido despachado y su entrega programada.
    """

    permission_classes = [IsAuthenticated, SoloPersonas, requiere('comercial.despachar_pedido')]

    def post(self, request, id):
        datos = serializers.DespachoSerializer(data=request.data)
        datos.is_valid(raise_exception=True)
        pedido, entrega = services.vta_05_despachar_entregar_pedido(usuario=request.user, pedido_id=id, **datos.validated_data)
        return Response({**serializers.PedidoSerializer(pedido).data, 'entrega': serializers.EntregaSerializer(entrega).data})


class EstadoEntrega(APIView):
    """VTA-05 · POST /api/v1/comercial/entregas/{id}/estado/ {estado, evidencia_url, motivo_falla}: en ruta, entregada
    o fallida."""

    permission_classes = [IsAuthenticated, SoloPersonas, requiere('comercial.despachar_pedido')]

    def post(self, request, id):
        datos = serializers.EstadoEntregaSerializer(data=request.data)
        datos.is_valid(raise_exception=True)
        entrega = services.cambiar_estado_entrega(usuario=request.user, entrega_id=id, **datos.validated_data)
        return Response(serializers.EntregaSerializer(entrega).data)


class FacturarPedido(APIView):
    """VTA-06 · POST /api/v1/comercial/pedidos/{id}/facturar/: factura el pedido y la envía a la DIAN.

    Responde 201 con la factura (aceptada con CUFE, rechazada con el motivo, o pendiente si el proveedor no respondió).
    """

    permission_classes = [IsAuthenticated, SoloPersonas, requiere('comercial.facturar')]  # la IA no factura

    def post(self, request, id):
        factura = services.vta_06_facturar_electronicamente(usuario=request.user, pedido_id=id)
        return Response(serializers.FacturaSerializer(factura).data, status=status.HTTP_201_CREATED)


class Cartera(APIView):
    """VTA-08 · GET /api/v1/comercial/cartera/?cliente=<id>: saldo por factura y por edad de la deuda."""

    permission_classes = [IsAuthenticated, requiere('comercial.ver_cartera')]

    def get(self, request):
        cliente = request.query_params.get('cliente')
        if cliente is not None and not cliente.isdigit():
            raise ValidationError({'cliente': 'Debe ser el id del cliente'})
        return Response(services.vta_08_vender_credito_controlar_cartera(usuario=request.user, cliente_id=cliente and int(cliente)))


class ConfirmarPago(APIView):
    """VTA-07 · POST /api/v1/comercial/pagos/{id}/confirmar/: el contador lo vio en la cuenta y baja el saldo."""

    permission_classes = [IsAuthenticated, SoloPersonas, requiere('comercial.confirmar_pago')]  # 2a: un agente no confirma

    def post(self, request, id):
        return Response(serializers.PagoSerializer(services.vta_07_registrar_confirmar_pago(usuario=request.user, pago_id=id)).data)


class ReversarPago(APIView):
    """VTA-07 3a · POST /api/v1/comercial/pagos/{id}/reversar/ {motivo}: el saldo vuelve y se avisa al vendedor."""

    permission_classes = [IsAuthenticated, SoloPersonas, requiere('comercial.confirmar_pago')]

    def post(self, request, id):
        datos = serializers.ReversoSerializer(data=request.data)
        datos.is_valid(raise_exception=True)
        pago = services.reversar_pago(usuario=request.user, pago_id=id, **datos.validated_data)
        return Response(serializers.PagoSerializer(pago).data)


# CRUD de comercial.factura en /api/v1/comercial/facturas/
class FacturaViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.Factura.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.FacturaSerializer
    # Solo consulta: la factura nace con POST /pedidos/{id}/facturar/ (VTA-06) y emitida no se edita
    http_method_names = ['get', 'head', 'options']


# CRUD de comercial.pago en /api/v1/comercial/pagos/
class PagoViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.Pago.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.PagoSerializer


# CRUD de comercial.entrega en /api/v1/comercial/entregas/
class EntregaViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.Entrega.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.EntregaSerializer


# CRUD de comercial.reserva_lote en /api/v1/comercial/reservas-lote/
class ReservaLoteViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.ReservaLote.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.ReservaLoteSerializer


# CRUD de comercial.retiro_lote en /api/v1/comercial/retiros-lote/
class RetiroLoteViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'comercial.retirar_lote'
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.RetiroLote.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.RetiroLoteSerializer

    def perform_create(self, serializer):  # VTA-12: comercial.abrir_retiro() bloquea el lote y crea los avisos
        serializer.instance = services.vta_12_retirar_lote_mercado(usuario=self.request.user, **serializer.validated_data)

    def perform_update(self, serializer):
        raise ValidationError({'estado': 'Un retiro no se edita: registre los avisos en /retiros-lote/{id}/avisos/ y ciérrelo con /cerrar/'})


class Trazabilidad(APIView):
    """VTA-11 paso 4 · GET /api/v1/comercial/trazabilidad/{lote}/: huellas del lote y a qué pedidos y clientes llegó."""

    permission_classes = [IsAuthenticated, requiere('comercial.ver_trazabilidad')]

    def get(self, request, lote):
        return Response(services.vta_11_consultar_trazabilidad_lote(lote_id=lote, interno=True))


class TrazabilidadPublica(APIView):
    """VTA-11 · GET /api/v1/publico/trazabilidad/<finca>.<lote>/: lo que ve el cliente al escanear el QR (sin clientes).

    Llega sin sesión: como en ADO-06, la finca del código fija la seguridad por filas."""

    permission_classes = []
    authentication_classes = []
    throttle_classes = [LimitePublico]

    def get(self, request, codigo):
        finca, _, lote = codigo.partition('.')
        if not (finca.isdigit() and lote.isdigit()):
            raise NotFound('El lote no existe')
        fijar(Contexto(predio_id=int(finca)))
        return Response(services.vta_11_consultar_trazabilidad_lote(lote_id=int(lote)))


class CerrarRetiro(APIView):
    """VTA-12 paso 4 · POST /api/v1/comercial/retiros-lote/{id}/cerrar/: con todos los clientes avisados."""

    permission_classes = [IsAuthenticated, SoloPersonas, requiere('comercial.retirar_lote')]

    def post(self, request, id):
        return Response(serializers.RetiroLoteSerializer(services.cerrar_retiro(usuario=request.user, retiro_id=id)).data)


# CRUD de comercial.retiro_aviso en /api/v1/comercial/retiros-aviso/
class RetiroAvisoViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'comercial.retirar_lote'
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.RetiroAviso.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.RetiroAvisoSerializer

    def perform_create(self, serializer):
        raise ValidationError({'retiro_lote': 'Los avisos los crea el retiro, uno por cliente que recibió el lote'})

    def perform_update(self, serializer):  # VTA-12 3a y 4: aviso a mano y lo devuelto
        serializer.instance = services.registrar_aviso_retiro(usuario=self.request.user, aviso=serializer.instance,
                                                              **serializer.validated_data)


# CRUD de comercial.pedido_recurrente en /api/v1/comercial/pedidos-recurrente/
class PedidoRecurrenteViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.PedidoRecurrente.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.PedidoRecurrenteSerializer


# CRUD de comercial.pedido_recurrente_detalle en /api/v1/comercial/pedidos-recurrente-detalle/
class PedidoRecurrenteDetalleViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.PedidoRecurrenteDetalle.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.PedidoRecurrenteDetalleSerializer

    def perform_create(self, serializer):  # VTA-09: el producto debe tener precio vigente en la lista del cliente
        services.guardar_linea_recurrente(serializer)

    perform_update = perform_create


# CRUD de comercial.permuta en /api/v1/comercial/permutas/
class PermutaViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'comercial.registrar_permuta'
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.Permuta.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.PermutaSerializer

    def perform_create(self, serializer):  # VTA-10: comercial.aplicar_permuta() valida y crea el pago de compensación
        serializer.instance = services.vta_10_registrar_permuta(usuario=self.request.user, **serializer.validated_data)

    def perform_update(self, serializer):
        raise ValidationError({'valor_compensado': 'Una permuta no se edita: ya compensó la factura'})


# CRUD de comercial.huella_trazabilidad en /api/v1/comercial/huellas-trazabilidad/
class HuellaTrazabilidadViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.HuellaTrazabilidad.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.HuellaTrazabilidadSerializer
