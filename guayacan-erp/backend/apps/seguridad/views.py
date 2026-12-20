"""Vistas (endpoints CRUD) del esquema seguridad.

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
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from guayacan.permisos import SoloPersonas, requiere
from guayacan.vistas import VistaModelo

from . import models, serializers, services


# CRUD de seguridad.factor_autenticacion en /api/v1/seguridad/factores-autenticacion/
class RevocarFactores(APIView):
    """SEG-02 5a · POST /api/v1/seguridad/factores-autenticacion/revocar/ {usuario}: perdió el celular. Apaga su TOTP y sus
    códigos de respaldo y cierra sus sesiones; al entrar inscribe uno nuevo (seguridad.revocar_factor; solo personas)."""

    permission_classes = [IsAuthenticated, SoloPersonas, requiere('seguridad.revocar_factor')]

    def post(self, request):
        datos = serializers.RevocarFactoresSerializer(data=request.data)
        datos.is_valid(raise_exception=True)
        return Response({'factores_revocados': services.seg_02_revocar_factores(usuario_id=datos.validated_data['usuario'])})


class FactorAutenticacionViewSet(VistaModelo):
    # Seguridad: solo quien atiende alertas (administrador) ve o toca esto
    permission_classes = [IsAuthenticated, requiere('seguridad.atender_alerta')]
    http_method_names = ['get', 'head', 'options']  # solo lectura: los inscribe la persona en SEG-02
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.FactorAutenticacion.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.FactorAutenticacionSerializer


# CRUD de seguridad.sesion_usuario en /api/v1/seguridad/sesiones-usuario/
class SesionUsuarioViewSet(VistaModelo):
    # Seguridad: solo quien atiende alertas (administrador) ve o toca esto
    permission_classes = [IsAuthenticated, requiere('seguridad.atender_alerta')]
    http_method_names = ['get', 'head', 'options']  # solo lectura: las crea el inicio de sesión (SEG-01)
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.SesionUsuario.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.SesionUsuarioSerializer


# CRUD de seguridad.intento_acceso en /api/v1/seguridad/intentos-acceso/
class IntentoAccesoViewSet(VistaModelo):
    # Seguridad: solo quien atiende alertas (administrador) ve o toca esto
    permission_classes = [IsAuthenticated, requiere('seguridad.atender_alerta')]
    http_method_names = ['get', 'head', 'options']  # solo lectura: los registra seguridad.registrar_intento()
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.IntentoAcceso.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.IntentoAccesoSerializer


# CRUD de seguridad.regla_deteccion en /api/v1/seguridad/reglas-deteccion/
class ReglaDeteccionViewSet(VistaModelo):
    # Seguridad: solo quien atiende alertas (administrador) ve o toca esto
    permission_classes = [IsAuthenticated, requiere('seguridad.atender_alerta')]
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.ReglaDeteccion.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.ReglaDeteccionSerializer


# CRUD de seguridad.bloqueo en /api/v1/seguridad/bloqueos/
class BloqueoViewSet(VistaModelo):
    # Seguridad: solo quien atiende alertas (administrador) ve o toca esto
    permission_classes = [IsAuthenticated, requiere('seguridad.atender_alerta')]
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.Bloqueo.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.BloqueoSerializer


# CRUD de seguridad.senuelo en /api/v1/seguridad/senuelos/
class SenueloViewSet(VistaModelo):
    # Seguridad: solo quien atiende alertas (administrador) ve o toca esto
    permission_classes = [IsAuthenticated, requiere('seguridad.atender_alerta')]
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.Senuelo.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.SenueloSerializer


# CRUD de seguridad.alerta_seguridad en /api/v1/seguridad/alertas-seguridad/
class AlertaSeguridadViewSet(VistaModelo):
    # Seguridad: solo quien atiende alertas (administrador) ve o toca esto
    permission_classes = [IsAuthenticated, requiere('seguridad.atender_alerta')]
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.AlertaSeguridad.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.AlertaSeguridadSerializer
    http_method_names = ['get', 'patch', 'head', 'options']  # las alertas las crea la base

    def perform_update(self, serializer):
        # La base solo deja actualizar la atención (estado, incidente): se guardan solo los campos que llegaron
        for campo, valor in serializer.validated_data.items():
            setattr(serializer.instance, campo, valor)
        serializer.instance.save(update_fields=list(serializer.validated_data))
        serializer.instance.refresh_from_db()


# CRUD de seguridad.incidente en /api/v1/seguridad/incidentes/
class IncidenteViewSet(VistaModelo):
    # Seguridad: solo quien atiende alertas (administrador) ve o toca esto
    permission_classes = [IsAuthenticated, requiere('seguridad.atender_alerta')]
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.Incidente.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.IncidenteSerializer


# CRUD de seguridad.ejecucion_prueba en /api/v1/seguridad/ejecuciones-prueba/
class EjecucionPruebaViewSet(VistaModelo):
    # Seguridad: solo quien atiende alertas (administrador) ve o toca esto
    permission_classes = [IsAuthenticated, requiere('seguridad.atender_alerta')]
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.EjecucionPrueba.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.EjecucionPruebaSerializer
    http_method_names = ['get', 'post', 'head', 'options']  # SEG-06: solo inserción


# CRUD de seguridad.copia_seguridad en /api/v1/seguridad/copias-seguridad/
class CopiaSeguridadViewSet(VistaModelo):
    # Seguridad: solo quien atiende alertas (administrador) ve o toca esto
    permission_classes = [IsAuthenticated, requiere('seguridad.atender_alerta')]
    http_method_names = ['get', 'head', 'options']  # solo lectura: las registra el script de copias (SEG-07)
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.CopiaSeguridad.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.CopiaSeguridadSerializer


class Tablero(APIView):
    """SEG-04 paso 1 · GET /api/v1/seguridad/tablero/: alertas de 24 horas, bloqueos activos, fallos de acceso, última copia
    y última corrida de pruebas por tipo (permiso seguridad.atender_alerta)."""

    permission_classes = [IsAuthenticated, requiere('seguridad.atender_alerta')]

    def get(self, request):
        return Response(services.seg_04_tablero())


class MotivoSerializer(drf.Serializer):
    motivo = drf.CharField(required=False, allow_blank=True)  # la base lo exige (422)
    todas = drf.BooleanField(required=False, default=False)


class RevocarSesion(APIView):
    """SEG-05 · POST /api/v1/seguridad/sesiones/{id}/revocar/ {motivo, todas?}: cierra esa sesión o todas las del usuario;
    el siguiente uso de su token responde 401 (permiso seguridad.atender_alerta; solo personas)."""

    permission_classes = [IsAuthenticated, SoloPersonas, requiere('seguridad.atender_alerta')]

    def post(self, request, id):
        datos = MotivoSerializer(data=request.data)
        datos.is_valid(raise_exception=True)
        return Response({'revocadas': services.seg_05_revocar(sesion_id=id, motivo=datos.validated_data.get('motivo') or None,
                                                              todas=datos.validated_data['todas'])})


class LevantarBloqueo(APIView):
    """SEG-05 paso 4 · POST /api/v1/seguridad/bloqueos/{id}/levantar/ {motivo} (permiso seguridad.atender_alerta)."""

    permission_classes = [IsAuthenticated, SoloPersonas, requiere('seguridad.atender_alerta')]

    def post(self, request, id):
        datos = MotivoSerializer(data=request.data)
        datos.is_valid(raise_exception=True)
        bloqueo = services.seg_05_levantar_bloqueo(usuario=request.user, bloqueo_id=id, motivo=datos.validated_data.get('motivo') or None)
        return Response(serializers.BloqueoSerializer(bloqueo).data)
