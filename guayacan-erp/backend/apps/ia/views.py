"""Vistas (endpoints CRUD) del esquema ia.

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
from rest_framework import mixins
from rest_framework import serializers as drf
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from guayacan.permisos import EscribeConPermiso, SoloPersonas, requiere
from guayacan.vistas import VistaModelo

from . import models, serializers, services


# CRUD de ia.agente en /api/v1/ia/agentes/
class AgenteViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'ia.configurar_agentes'  # IA-01: administrador; paso 3: pausar = PATCH {activo: false}
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.Agente.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.AgenteSerializer


# CRUD de ia.herramienta en /api/v1/ia/herramientas/
class HerramientaViewSet(VistaModelo):
    # Catálogo que define el servidor MCP (código): por la API solo se consulta
    http_method_names = ['get', 'head', 'options']
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.Herramienta.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.HerramientaSerializer


# CRUD de ia.agente_herramienta en /api/v1/ia/agentes/{id}/herramientas/
class AgenteHerramientaViewSet(EscribeConPermiso, mixins.DestroyModelMixin, VistaModelo):
    permiso_escritura = 'ia.configurar_agentes'  # IA-01: ligar o quitar herramientas (mínimo privilegio)
    queryset = models.AgenteHerramienta.objects.all()
    serializer_class = serializers.AgenteHerramientaSerializer

    def create(self, request, *args, **kwargs):
        respuesta = super().create(request, *args, **kwargs)
        herramienta = models.Herramienta.objects.get(pk=respuesta.data['herramienta'])
        if herramienta.tipo == 'escritura' or herramienta.requiere_aprobacion:
            # 2a: lo que escribe sobre dinero o personas siempre pasa por la bandeja (IA-02)
            respuesta.data['advertencia'] = (f'{herramienta.codigo} escribe datos: la acción final siempre irá a la bandeja '
                                             'de aprobaciones para que una persona la decida')
        return respuesta


# CRUD de ia.solicitud_aprobacion en /api/v1/ia/solicitudes-aprobacion/
class SolicitudAprobacionViewSet(VistaModelo):
    # Los agentes crean solicitudes; una persona las resuelve con /aprobar/ o /rechazar/ (no se editan)
    queryset = models.SolicitudAprobacion.objects.order_by('vence_en', 'id')
    serializer_class = serializers.SolicitudAprobacionSerializer
    http_method_names = ['get', 'post', 'head', 'options']

    def get_queryset(self):
        # IA-02 paso 1: ?estado=pendiente es la bandeja
        estado = self.request.query_params.get('estado')
        return super().get_queryset().filter(estado=estado) if estado else super().get_queryset()


# CRUD de ia.documento_conocimiento en /api/v1/ia/documentos-conocimiento/
class DocumentoConocimientoViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.DocumentoConocimiento.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.DocumentoConocimientoSerializer


# CRUD de ia.fragmento_conocimiento en /api/v1/ia/fragmentos-conocimiento/
class FragmentoConocimientoViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.FragmentoConocimiento.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.FragmentoConocimientoSerializer


# CRUD de ia.recomendacion en /api/v1/ia/recomendaciones/
class RecomendacionViewSet(VistaModelo):
    # IA-04: el agente las crea; una persona decide con /decidir/ y cierra con /cerrar/ (no se editan)
    queryset = models.Recomendacion.objects.order_by('-creado_en', '-id')
    serializer_class = serializers.RecomendacionSerializer
    http_method_names = ['get', 'post', 'head', 'options']

    def get_queryset(self):
        estado = self.request.query_params.get('estado')
        return super().get_queryset().filter(estado=estado) if estado else super().get_queryset()


# CRUD de ia.evaluacion_respuesta en /api/v1/ia/evaluaciones-respuesta/
class EvaluacionRespuestaViewSet(VistaModelo):
    # IA-05: una calificación no se edita; la revisión semanal filtra por ?agente=&origen=&desde=&hasta=
    queryset = models.EvaluacionRespuesta.objects.order_by('-creado_en', '-id')
    serializer_class = serializers.EvaluacionRespuestaSerializer
    http_method_names = ['get', 'post', 'head', 'options']

    def get_queryset(self):
        p, qs, fecha = self.request.query_params, super().get_queryset(), drf.DateField()
        if p.get('agente'):
            qs = qs.filter(agente_id=drf.IntegerField().to_internal_value(p['agente']))
        if p.get('origen'):
            qs = qs.filter(origen=p['origen'])
        if p.get('desde'):
            qs = qs.filter(creado_en__date__gte=fecha.to_internal_value(p['desde']))
        if p.get('hasta'):
            qs = qs.filter(creado_en__date__lte=fecha.to_internal_value(p['hasta']))
        return qs

    def perform_create(self, serializer):
        ctx = getattr(self.request, 'contexto_finca', None)
        serializer.instance = services.ia_05_evaluar_respuesta(usuario=self.request.user, es_agente=bool(ctx and ctx.agente_id),
                                                               **serializer.validated_data)


# CRUD de ia.consumo_ia en /api/v1/ia/consumos/
class ConsumoIaViewSet(VistaModelo):
    # IA-06: lo escribe el orquestador con ia.registrar_consumo(); por la API solo se consulta
    queryset = models.ConsumoIa.objects.order_by('-fecha', 'agente_id', 'modelo')
    serializer_class = serializers.ConsumoIaSerializer
    http_method_names = ['get', 'head', 'options']

    def get_queryset(self):
        # Paso 3: ?desde=&hasta=&agente= para el panel de costo por agente y por mes
        p, qs, fecha = self.request.query_params, super().get_queryset(), drf.DateField()
        if p.get('desde'):
            qs = qs.filter(fecha__gte=fecha.to_internal_value(p['desde']))
        if p.get('hasta'):
            qs = qs.filter(fecha__lte=fecha.to_internal_value(p['hasta']))
        if p.get('agente'):
            qs = qs.filter(agente_id=drf.IntegerField().to_internal_value(p['agente']))
        return qs


# CRUD de ia.regla_conversacion en /api/v1/ia/reglas-conversacion/
class ReglaConversacionViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.ReglaConversacion.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.ReglaConversacionSerializer


# CRUD de ia.escalamiento en /api/v1/ia/escalamientos/
class EscalamientoViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.Escalamiento.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.EscalamientoSerializer


# CRUD de ia.modelo_pronostico en /api/v1/ia/modelos-pronostico/
class ModeloPronosticoViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.ModeloPronostico.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.ModeloPronosticoSerializer


# CRUD de ia.pronostico_demanda en /api/v1/ia/pronosticos-demanda/
class PronosticoDemandaViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.PronosticoDemanda.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.PronosticoDemandaSerializer


# CRUD de ia.diagnostico_imagen en /api/v1/ia/diagnosticos-imagen/
class DiagnosticoImagenViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.DiagnosticoImagen.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.DiagnosticoImagenSerializer


# CRUD de ia.escenario en /api/v1/ia/escenarios/
class EscenarioViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.Escenario.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.EscenarioSerializer


# CRUD de ia.decision en /api/v1/ia/decisiones/
class DecisionViewSet(VistaModelo):
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.Decision.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.DecisionSerializer


class ResolverSolicitud(APIView):
    """IA-02 · POST /api/v1/ia/solicitudes-aprobacion/{id}/aprobar/ {carga?, comentario?} y .../rechazar/ {motivo}
    (permiso ia.resolver_bandeja; solo personas)."""

    permission_classes = [IsAuthenticated, SoloPersonas, requiere('ia.resolver_bandeja')]
    aprobar = None  # lo fija urls.py

    def post(self, request, id):
        if self.aprobar:
            datos = serializers.AprobarSolicitudSerializer(data=request.data)
            datos.is_valid(raise_exception=True)
            argumentos = {'carga': datos.validated_data.get('carga'), 'motivo': datos.validated_data.get('comentario') or None}
        else:
            datos = serializers.RechazarSolicitudSerializer(data=request.data)
            datos.is_valid(raise_exception=True)
            argumentos = {'motivo': datos.validated_data.get('motivo') or None}
        solicitud = services.ia_02_resolver_solicitud(usuario=request.user, solicitud_id=id, aprobar=self.aprobar, **argumentos)
        return Response(serializers.SolicitudAprobacionSerializer(solicitud).data)


class DecidirRecomendacion(APIView):
    """IA-04 paso 2 · POST /api/v1/ia/recomendaciones/{id}/decidir/ {decision: aceptar | descartar, motivo}
    (permiso ia.decidir_recomendacion: administrador y familia; solo personas)."""

    permission_classes = [IsAuthenticated, SoloPersonas, requiere('ia.decidir_recomendacion')]

    def post(self, request, id):
        datos = serializers.DecidirRecomendacionSerializer(data=request.data)
        datos.is_valid(raise_exception=True)
        recomendacion = services.ia_04_decidir_recomendacion(recomendacion_id=id, aceptar=datos.validated_data['decision'] == 'aceptar',
                                                             motivo=datos.validated_data.get('motivo') or None)
        return Response(serializers.RecomendacionSerializer(recomendacion).data)


class CerrarRecomendacion(APIView):
    """IA-04 paso 3 · POST /api/v1/ia/recomendaciones/{id}/cerrar/ {resultado} (mismo permiso)."""

    permission_classes = [IsAuthenticated, SoloPersonas, requiere('ia.decidir_recomendacion')]

    def post(self, request, id):
        datos = serializers.CerrarRecomendacionSerializer(data=request.data)
        datos.is_valid(raise_exception=True)
        recomendacion = services.ia_04_cerrar_recomendacion(recomendacion_id=id, resultado=datos.validated_data.get('resultado') or None)
        return Response(serializers.RecomendacionSerializer(recomendacion).data)
