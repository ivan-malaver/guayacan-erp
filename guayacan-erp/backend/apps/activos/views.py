"""Vistas (endpoints CRUD) del esquema activos.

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


# CRUD de activos.activo en /api/v1/activos/activos/
class ActivoViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'activos.gestionar_activos'  # ACT-01
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.Activo.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.ActivoSerializer


# CRUD de activos.plan_mantenimiento en /api/v1/activos/planes-mantenimiento/
class PlanMantenimientoViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'activos.gestionar_activos'  # ACT-01 paso 2
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.PlanMantenimiento.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.PlanMantenimientoSerializer


# CRUD de activos.orden_trabajo en /api/v1/activos/ordenes-trabajo/
class OrdenTrabajoViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'activos.gestionar_mantenimiento'  # ACT-03: correctiva a mano
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.OrdenTrabajo.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.OrdenTrabajoSerializer


# CRUD de activos.repuesto_orden en /api/v1/activos/ordenes-trabajo/{id}/repuestos/
class RepuestoOrdenViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'activos.registrar_uso'  # ACT-03 paso 3: quien hace el mantenimiento
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.RepuestoOrden.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.RepuestoOrdenSerializer


# CRUD de activos.uso_activo en /api/v1/activos/usos-activo/
class UsoActivoViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'activos.registrar_uso'  # ACT-02
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.UsoActivo.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.UsoActivoSerializer


# CRUD de activos.depreciacion en /api/v1/activos/depreciaciones/
class DepreciacionViewSet(VistaModelo):
    # Solo lectura: la calcula activos.depreciar_y_registrar (ACT-04)
    http_method_names = ['get', 'head', 'options']
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.Depreciacion.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.DepreciacionSerializer


class GenerarOrdenes(APIView):
    """ACT-03 · POST /api/v1/activos/ordenes-trabajo/generar/ {fecha}: crea las órdenes de los planes vencidos."""
    permission_classes = [IsAuthenticated, requiere('activos.gestionar_mantenimiento')]

    def post(self, request):
        datos = serializers.GenerarOrdenes(data=request.data)
        datos.is_valid(raise_exception=True)
        ordenes = services.act_03_generar_cerrar_ordenes_mantenimiento(usuario=request.user, **datos.validated_data)
        return Response(serializers.OrdenTrabajoSerializer(ordenes, many=True).data)


class CerrarOrdenTrabajo(APIView):
    """ACT-03 paso 4 · POST /api/v1/activos/ordenes-trabajo/{id}/cerrar/ {lectura_cierre, costo_mano_obra}."""
    permission_classes = [IsAuthenticated, requiere('activos.gestionar_mantenimiento')]

    def post(self, request, id):
        datos = serializers.CierreOrden(data=request.data)
        datos.is_valid(raise_exception=True)
        orden = services.cerrar_orden_trabajo(orden=get_object_or_404(models.OrdenTrabajo, pk=id), **datos.validated_data)
        return Response(serializers.OrdenTrabajoSerializer(orden).data)


class Depreciar(APIView):
    """ACT-04 · POST /api/v1/activos/depreciar/?mes=: deprecia el mes y deja su comprobante en borrador."""
    permission_classes = [IsAuthenticated, SoloPersonas, requiere('activos.depreciar')]

    def post(self, request):
        datos = serializers.Mes(data=request.query_params)
        datos.is_valid(raise_exception=True)
        return Response(services.act_04_depreciar_activos_mes(usuario=request.user, **datos.validated_data))
