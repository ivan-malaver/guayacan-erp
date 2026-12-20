"""API B2B (empresa a empresa) bajo /api/b2b/v1/  ·  caso de uso NUC-10, fase 3, función por finca api_b2b.

Para qué: hoteles y restaurantes con sistema propio consultan el catálogo y hacen pedidos automáticamente,
con una llave de API (nucleo.llave_api) en vez de usuario y contraseña (cabecera «Authorization: Llave ...»).
"""
from django.urls import path

from apps.nucleo.views import CatalogoB2B, PedidoB2B

urlpatterns = [
    # Catálogo con precios del cliente
    path('catalogo/', CatalogoB2B.as_view(), name='nuc-10-catalogo'),
    # Crear un pedido desde el sistema del cliente
    path('pedidos/', PedidoB2B.as_view(), name='nuc-10-pedidos'),
]
