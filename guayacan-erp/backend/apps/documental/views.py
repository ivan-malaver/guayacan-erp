"""Vistas (endpoints CRUD) del esquema documental.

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

from guayacan.permisos import EscribeConPermiso, SoloPersonas, requiere
from guayacan.vistas import VistaModelo

from . import models, serializers, services


# CRUD de documental.documento en /api/v1/documental/documentos/
class DocumentoViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'documental.gestionar'  # DOC-01: administrador y encargado
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.Documento.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.DocumentoSerializer


# CRUD de documental.version_documento en /api/v1/documental/documentos/{id}/versiones/
class VersionDocumentoViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'documental.gestionar'  # DOC-01: subir la versión (borrador)
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.VersionDocumento.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.VersionDocumentoSerializer


# CRUD de documental.vinculo_documento en /api/v1/documental/vinculos-documento/
class VinculoDocumentoViewSet(EscribeConPermiso, VistaModelo):
    permiso_escritura = 'documental.gestionar'  # DOC-02
    # Filas que puede ver la vista (la base ya filtra por la finca de la sesión)
    queryset = models.VinculoDocumento.objects.all()
    # Cómo se convierten y validan los datos
    serializer_class = serializers.VinculoDocumentoSerializer


class CambiarEstadoVersion(APIView):
    """DOC-01 pasos 3 y 4 · POST /api/v1/documental/documentos/{id}/versiones/{v}/enviar/ y .../aprobar/
    (permiso documental.aprobar; solo personas). Aprobar vuelve obsoletas las anteriores."""

    permission_classes = [IsAuthenticated, SoloPersonas, requiere('documental.aprobar')]
    estado = None  # 'en_revision' o 'aprobada', lo fija urls.py

    def post(self, request, padre, pk):
        version = services.doc_01_cambiar_estado(documento_id=padre, version_id=pk, estado=self.estado)
        return Response(serializers.VersionDocumentoSerializer(version).data)


class Vigentes(APIView):
    """DOC-02 y DOC-03 · GET /api/v1/documental/vigentes/?q=&situacion=&uso_agentes=: versión aprobada de cada documento,
    con su situación y los días para vencer. Un agente solo ve lo autorizado y no vencido (DOC-03 1a)."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        datos = serializers.VigentesParametros(data=request.query_params)
        datos.is_valid(raise_exception=True)
        ctx = getattr(request, 'contexto_finca', None)
        return Response(services.doc_02_vigentes(agente=bool(ctx and ctx.agente_id), **datos.validated_data))
