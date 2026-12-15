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


# CRUD de terceros.solicitud_titular en /api/v1/terceros/solicitudes-titular/
class SolicitudTitularViewSet(VistaModelo):
    # TER-03: los datos personales solo los ve y los trata quien atiende al titular (administrador)
    permission_classes = [IsAuthenticated, requiere('terceros.atender_titular')]
    queryset = models.SolicitudTitular.objects.all()
    serializer_class = serializers.SolicitudTitularSerializer
    # La solicitud no se edita ni se borra (la base tampoco lo deja): se cierra con /cerrar/
    http_method_names = ['get', 'post', 'head', 'options']


class CerrarSolicitudTitular(APIView):
    """TER-03 paso 4 · POST /api/v1/terceros/solicitudes-titular/{id}/cerrar/ {respuesta} (permiso terceros.atender_titular)."""

    permission_classes = [IsAuthenticated, requiere('terceros.atender_titular')]

    def post(self, request, id):
        solicitud = services.ter_03_cerrar_solicitud(solicitud_id=id, respuesta=request.data.get('respuesta'))
        return Response(serializers.SolicitudTitularSerializer(solicitud).data)


class DatosPersonales(APIView):
    """TER-03 paso 2 · GET /api/v1/terceros/terceros/{id}/datos-personales/: informe para el titular."""

    permission_classes = [IsAuthenticated, requiere('terceros.atender_titular')]

    def get(self, request, id):
        informe = services.ter_03_informe_titular(tercero_id=id)
        ficha = lambda serializer, fila: serializer(fila).data if fila else None  # noqa: E731
        return Response({
            'tercero': serializers.TerceroSerializer(informe['tercero']).data,
            'autorizaciones': serializers.ConsentimientoDatosSerializer(informe['autorizaciones'], many=True).data,
            'solicitudes': serializers.SolicitudTitularSerializer(informe['solicitudes'], many=True).data,
            'cliente': ficha(serializers.ClienteSerializer, informe['cliente']),
            'proveedor': ficha(serializers.ProveedorSerializer, informe['proveedor']),
            'empleado': ficha(serializers.EmpleadoSerializer, informe['empleado']),
            'registros': informe['registros'],
        })


class Anonimizar(APIView):
    """TER-03 paso 3 · POST /api/v1/terceros/terceros/{id}/anonimizar/: responde qué se borró y qué se conserva (3a)."""

    permission_classes = [IsAuthenticated, requiere('terceros.atender_titular')]

    def post(self, request, id):
        return Response({'explicacion': services.ter_03_anonimizar(tercero_id=id)})


# CRUD de terceros.cliente en /api/v1/terceros/clientes/
class ClienteViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'terceros.gestionar'  # TER-04: administrador, contador y vendedor
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.Cliente.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.ClienteSerializer


# CRUD de terceros.proveedor en /api/v1/terceros/proveedores/
class ProveedorViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'terceros.gestionar'  # TER-04: administrador, contador y vendedor
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.Proveedor.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.ProveedorSerializer


# CRUD de terceros.empleado en /api/v1/terceros/empleados/
class EmpleadoViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'terceros.gestionar_empleados'  # TER-04: administrador y contador (cargo y salario)
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.Empleado.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.EmpleadoSerializer
