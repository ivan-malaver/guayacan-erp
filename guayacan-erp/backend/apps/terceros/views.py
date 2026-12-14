"""Vistas (endpoints CRUD) del esquema terceros.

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
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from guayacan.permisos import EscribeConPermiso, requiere
from guayacan.vistas import VistaModelo

from . import models, serializers, services


# CRUD de terceros.tercero en /api/v1/terceros/terceros/
class TerceroViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'terceros.gestionar'  # TER-01: administrador, contador y vendedor
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.Tercero.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.TerceroSerializer

    def get_queryset(self):
        # TER-01 paso 1: buscar por documento antes de crear (1a: si existe se abre esa ficha)
        documento = self.request.query_params.get('documento')
        return super().get_queryset().filter(numero_documento=documento) if documento else super().get_queryset()


# CRUD de terceros.consentimiento_datos en /api/v1/terceros/consentimientos/
class ConsentimientoDatosViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'terceros.gestionar'  # TER-02
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.ConsentimientoDatos.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.ConsentimientoDatosSerializer
    # TER-02: la autorización no se edita (la base tampoco lo deja); se revoca con /revocar/ y se registra una nueva
    http_method_names = ['get', 'post', 'head', 'options']


class RevocarConsentimiento(APIView):
    """TER-02 · POST /api/v1/terceros/consentimientos/{id}/revocar/ (permiso terceros.gestionar)."""

    permission_classes = [IsAuthenticated, requiere('terceros.gestionar')]

    def post(self, request, id):
        consentimiento = services.ter_02_revocar_autorizacion(consentimiento_id=id)
        return Response(serializers.ConsentimientoDatosSerializer(consentimiento).data)


# CRUD de terceros.cliente en /api/v1/terceros/clientes/
class ClienteViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.Cliente.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.ClienteSerializer


# CRUD de terceros.proveedor en /api/v1/terceros/proveedores/
class ProveedorViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.Proveedor.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.ProveedorSerializer


# CRUD de terceros.empleado en /api/v1/terceros/empleados/
class EmpleadoViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.Empleado.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.EmpleadoSerializer
