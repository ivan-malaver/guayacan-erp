"""Vistas (endpoints CRUD) del esquema nucleo.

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
from rest_framework import serializers as drf
from rest_framework import status
from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed, NotAuthenticated
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from guayacan.autenticacion import ip_de
from guayacan.permisos import EscribeConPermiso, SoloPersonas, requiere
from guayacan.vistas import VistaModelo

from . import models, serializers, services


# CRUD de nucleo.usuario en /api/v1/nucleo/usuarios/
class UsuarioViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'nucleo.gestionar_usuarios'  # NUC-02: administrador
    queryset = models.Usuario.objects.all()
    serializer_class = serializers.UsuarioSerializer

    def get_queryset(self):
        # nucleo.usuario no es por finca: cada finca ve solo a quien tiene un rol en ella (usuario_rol sí tiene RLS)
        return super().get_queryset().filter(id__in=models.UsuarioRol.objects.values('usuario_id'))

    def create(self, request, *args, **kwargs):
        datos = self.get_serializer(data=request.data)
        datos.is_valid(raise_exception=True)
        usuario, nuevo = services.nuc_02_crear_usuario(**datos.validated_data)
        return Response(self.get_serializer(usuario).data, status=status.HTTP_201_CREATED if nuevo else status.HTTP_200_OK)


# CRUD de nucleo.rol en /api/v1/nucleo/roles/
class RolViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'nucleo.gestionar_usuarios'  # NUC-02
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.Rol.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.RolSerializer


# CRUD de nucleo.permiso en /api/v1/nucleo/permisos/
class PermisoViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'nucleo.gestionar_usuarios'  # NUC-02
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.Permiso.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.PermisoSerializer


# CRUD de nucleo.rol_permiso en /api/v1/nucleo/roles/{id}/permisos/
class RolPermisoViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'nucleo.gestionar_usuarios'  # NUC-02
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.RolPermiso.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.RolPermisoSerializer


# CRUD de nucleo.usuario_rol en /api/v1/nucleo/usuarios/{id}/roles/
class UsuarioRolViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'nucleo.gestionar_usuarios'  # NUC-02
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.UsuarioRol.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.UsuarioRolSerializer


# CRUD de nucleo.parametro en /api/v1/nucleo/parametros/
class ParametroViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'nucleo.gestionar_parametros'  # NUC-03: administrador y contador
    # La base deja ver los nacionales y los de la finca; escribir, solo los de la finca
    queryset = models.Parametro.objects.all()
    serializer_class = serializers.ParametroSerializer
    # Un valor no se edita: se registra el nuevo con la fecha desde la que rige
    http_method_names = ['get', 'post', 'head', 'options']

    def get_queryset(self):
        # NUC-03 pasos 1 y 2: ?clave= trae el historial de ese parámetro, el más reciente primero
        clave = self.request.query_params.get('clave')
        qs = super().get_queryset()
        return qs.filter(clave=clave).order_by('-vigente_desde', 'predio_id') if clave else qs

    def create(self, request, *args, **kwargs):
        datos = self.get_serializer(data=request.data)
        datos.is_valid(raise_exception=True)
        parametro, advertencia = services.nuc_03_registrar_parametro(**datos.validated_data)
        return Response({**self.get_serializer(parametro).data, 'advertencia': advertencia}, status=status.HTTP_201_CREATED)


# CRUD de nucleo.auditoria en /api/v1/nucleo/auditoria/
class AuditoriaViewSet(VistaModelo):
    # NUC-06: solo la leen administrador y contador; nadie la escribe por la API (la llena nucleo.auditar())
    permission_classes = [IsAuthenticated, requiere('nucleo.ver_auditoria')]
    queryset = models.Auditoria.objects.order_by('-ocurrido_en', '-id')
    serializer_class = serializers.AuditoriaSerializer
    http_method_names = ['get', 'head', 'options']

    def get_queryset(self):
        # Paso 1: ?tabla=&registro=&usuario=&desde=&hasta= (fechas AAAA-MM-DD; hasta incluye el día)
        p, qs = self.request.query_params, super().get_queryset()
        fecha = drf.DateField()
        if p.get('tabla'):
            qs = qs.filter(esquema_tabla=p['tabla'])
        if p.get('registro'):
            qs = qs.filter(registro_id=drf.IntegerField().to_internal_value(p['registro']))
        if p.get('usuario'):
            qs = qs.filter(usuario_id=drf.IntegerField().to_internal_value(p['usuario']))
        if p.get('desde'):
            qs = qs.filter(ocurrido_en__date__gte=fecha.to_internal_value(p['desde']))
        if p.get('hasta'):
            qs = qs.filter(ocurrido_en__date__lte=fecha.to_internal_value(p['hasta']))
        return qs


# CRUD de nucleo.evento_salida en /api/v1/nucleo/eventos-salida/
class EventoSalidaViewSet(VistaModelo):
    # Outbox: lo escriben los casos de uso y la base; por la API solo lo lee el administrador
    permission_classes = [IsAuthenticated, requiere('nucleo.gestionar_integraciones')]
    http_method_names = ['get', 'head', 'options']
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.EventoSalida.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.EventoSalidaSerializer


# CRUD de nucleo.predio en /api/v1/nucleo/predios/
class PredioViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'nucleo.configurar_finca'  # NUC-01: administrador
    # La base solo deja ver y cambiar la finca de la sesión; una finca nueva no se crea por aquí
    queryset = models.Predio.objects.all()
    serializer_class = serializers.PredioSerializer
    http_method_names = ['get', 'patch', 'head', 'options']


# CRUD de nucleo.zona en /api/v1/nucleo/zonas/
class ZonaViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'nucleo.configurar_finca'  # NUC-01: administrador; 5a: en desuso se desactiva (activa)
    queryset = models.Zona.objects.all()
    # La geometría se envía en EWKT, p. ej. 'SRID=9377;POLYGON((...))'; nucleo.validar_zona() la revisa
    serializer_class = serializers.ZonaSerializer

    def list(self, request, *args, **kwargs):
        # NUC-01 paso 5: ?formato=geojson entrega las zonas como FeatureCollection (WGS84) para el mapa
        if request.query_params.get('formato') == 'geojson':
            return Response(services.nuc_01_zonas_geojson())
        return super().list(request, *args, **kwargs)


# CRUD de nucleo.dispositivo_captura en /api/v1/nucleo/dispositivos-captura/
class DispositivoCapturaViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.DispositivoCaptura.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.DispositivoCapturaSerializer


# CRUD de nucleo.sincronizacion en /api/v1/nucleo/sincronizaciones/
class SincronizacionViewSet(VistaModelo):
    # Bitácora de NUC-05: la escribe /api/v1/sincronizacion/lote/; aquí solo se lee
    http_method_names = ['get', 'head', 'options']
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.Sincronizacion.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.SincronizacionSerializer


# CRUD de nucleo.funcionalidad en /api/v1/nucleo/funcionalidades/
class FuncionalidadViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'nucleo.gestionar_funciones'  # NUC-04: administrador, y nunca un agente
    # Las funciones de la finca vienen sembradas: se leen y se encienden o apagan con PATCH /funcionalidades/{codigo}/
    queryset = models.Funcionalidad.objects.order_by('fase', 'codigo')
    serializer_class = serializers.FuncionalidadSerializer
    lookup_field = 'codigo'
    http_method_names = ['get', 'patch', 'head', 'options']

    def get_permissions(self):
        return super().get_permissions() + ([SoloPersonas()] if self.request.method == 'PATCH' else [])


# CRUD de nucleo.nota_voz en /api/v1/nucleo/notas-voz/
class NotaVozViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'nucleo.registrar_nota_voz'  # NUC-07: grabar la nota (también sin conexión, NUC-05)
    queryset = models.NotaVoz.objects.all()
    serializer_class = serializers.NotaVozSerializer
    http_method_names = ['get', 'post', 'patch', 'head', 'options']

    def get_permissions(self):
        # NUC-07 paso 3: la transcripción y la propuesta las escribe el servicio de agentes, que sí puede ser un agente
        if self.request.method == 'PATCH':
            return [IsAuthenticated(), requiere('nucleo.interpretar_nota_voz')()]
        return super().get_permissions()


class ResolverNotaVoz(APIView):
    """NUC-07 · POST /api/v1/nucleo/notas-voz/{id}/confirmar/ {valores?} y .../descartar/ (nucleo.registrar_nota_voz;
    solo personas). Confirmar crea el registro propuesto; la base exige que sea quien grabó la nota."""

    permission_classes = [IsAuthenticated, SoloPersonas, requiere('nucleo.registrar_nota_voz')]
    confirmar = None  # lo fija urls.py

    def post(self, request, id):
        datos = serializers.ConfirmarNotaVozSerializer(data=request.data)
        datos.is_valid(raise_exception=True)
        nota = services.nuc_07_resolver_nota_voz(usuario=request.user, nota_id=id, confirmar=self.confirmar,
                                                 valores=datos.validated_data.get('valores'))
        return Response(serializers.NotaVozSerializer(nota).data)


# CRUD de nucleo.llave_api en /api/v1/nucleo/llaves-api/
class LlaveApiViewSet(VistaModelo):
    # NUC-10: una llave de API abre la finca a un tercero; solo el administrador las ve y las crea
    permission_classes = [IsAuthenticated, SoloPersonas, requiere('nucleo.gestionar_integraciones')]
    queryset = models.LlaveApi.objects.all()
    serializer_class = serializers.LlaveApiSerializer
    http_method_names = ['get', 'post', 'patch', 'head', 'options']  # 3a: se revoca con PATCH {activa: false}

    def create(self, request, *args, **kwargs):
        datos = self.get_serializer(data=request.data)
        datos.is_valid(raise_exception=True)
        fila, llave = services.nuc_10_crear_llave(**datos.validated_data)
        # Paso 2: la llave completa se muestra esta única vez; la base solo guarda su huella
        return Response({**self.get_serializer(fila).data, 'llave': llave}, status=status.HTTP_201_CREATED)


# CRUD de nucleo.webhook_suscripcion en /api/v1/nucleo/webhooks-suscripcion/
class WebhookSuscripcionViewSet(VistaModelo):
    permission_classes = [IsAuthenticated, SoloPersonas, requiere('nucleo.gestionar_integraciones')]  # NUC-10
    http_method_names = ['get', 'post', 'patch', 'head', 'options']
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.WebhookSuscripcion.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.WebhookSuscripcionSerializer


# CRUD de nucleo.webhook_entrega en /api/v1/nucleo/webhooks-entrega/
class WebhookEntregaViewSet(VistaModelo):
    permission_classes = [IsAuthenticated, requiere('nucleo.gestionar_integraciones')]  # NUC-10
    http_method_names = ['get', 'head', 'options']  # las entregas las registra el despachador
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.WebhookEntrega.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.WebhookEntregaSerializer


# ---------------------------------------------------------------------------- API B2B (NUC-10) bajo /api/b2b/v1/
class ClienteB2B:
    """El «usuario» de una petición B2B: el tercero dueño de la llave y lo que su llave le deja hacer."""
    is_authenticated = True
    pk = None

    def __init__(self, tercero_id, alcances):
        self.tercero_id, self.alcances = tercero_id, alcances


class AutenticacionLlave(BaseAuthentication):
    """NUC-10 paso 3 · Cabecera «Authorization: Llave gyc_xxxxxxxx.<secreto>». La base reconoce la llave y fija su finca."""

    def authenticate(self, request):
        partes = request.META.get('HTTP_AUTHORIZATION', '').split()
        if len(partes) != 2 or partes[0] != 'Llave':
            return None
        encontrada = services.nuc_10_autenticar_llave(partes[1], ip_de(request))
        if encontrada is None:
            raise AuthenticationFailed('La llave no es válida, está vencida o fue revocada')
        return ClienteB2B(*encontrada), partes[1]

    def authenticate_header(self, request):
        return 'Llave'  # así la respuesta sin llave es 401 y no 403


class TieneAlcance(BasePermission):
    """La llave trae el alcance que pide la vista (catalogo:leer, pedidos:crear)."""
    message = 'La llave no tiene este alcance'

    def has_permission(self, request, view):
        return view.alcance in getattr(request.user, 'alcances', ())


class VistaB2B(APIView):
    authentication_classes = [AutenticacionLlave]
    permission_classes = [IsAuthenticated, TieneAlcance]
    alcance = None

    def handle_exception(self, exc):
        respuesta = super().handle_exception(exc)
        # 3b: la alerta y el bloqueo de la IP que dejó la llave señuelo se guardan aunque la respuesta sea 401
        respuesta.conservar_transaccion = isinstance(exc, (AuthenticationFailed, NotAuthenticated))
        return respuesta


class CatalogoB2B(VistaB2B):
    """GET /api/b2b/v1/catalogo/ · Lo disponible con el precio de la lista del cliente."""
    alcance = 'catalogo:leer'

    def get(self, request):
        return Response(services.nuc_10_catalogo(request.user.tercero_id))


class PedidoB2B(VistaB2B):
    """POST /api/b2b/v1/pedidos/ {lineas: [{sku, cantidad}], fecha_entrega_programada?, direccion_entrega?} · Entra en borrador."""
    alcance = 'pedidos:crear'

    def post(self, request):
        datos = serializers.PedidoB2BSerializer(data=request.data)
        datos.is_valid(raise_exception=True)
        pedido = services.nuc_10_crear_pedido(request.user.tercero_id, **datos.validated_data)
        return Response({'numero': pedido.numero, 'estado': pedido.estado, 'total': pedido.total}, status=status.HTTP_201_CREATED)
