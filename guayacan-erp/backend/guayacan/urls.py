"""Rutas transversales bajo /api/v1/: autenticación, finca, sincronización, consultas públicas y webhook de pagos.

«Transversal» = no pertenece a una sola app. Estas rutas se cargan ANTES que las de las apps (ver
config/urls.py); por eso /api/v1/nucleo/mis-fincas/ se resuelve aquí y no en apps/nucleo/urls.py.
"""
from django.urls import path

from apps.adopcion.views import AvisoPago, FichaPorEnlace
from apps.comercial.views import TrazabilidadPublica

from .autenticacion import ConfirmarRecuperacion, Ingreso, InscribirDobleFactor, MisFincas, Recuperar, Refresco, VerificarDobleFactor
from .sincronizacion import SincronizarLote
from .vistas import PorConstruirPublico

urlpatterns = [
    # SEG-01 · Iniciar sesión: recibe correo y contraseña y devuelve los tokens de acceso y de refresco
    path('auth/token/', Ingreso.as_view(), name='auth-token'),
    # Renueva el token de acceso (dura 30 minutos) con el de refresco, mientras la sesión (12 horas) siga abierta
    path('auth/token/refrescar/', Refresco.as_view(), name='auth-refrescar'),
    # SEG-01 y SEG-02 · Doble factor y recuperación de contraseña
    path('auth/doble-factor/verificar/', VerificarDobleFactor.as_view(), name='seg-01-verificar'),
    path('auth/doble-factor/inscribir/', InscribirDobleFactor.as_view(), name='seg-02-inscribir'),
    path('auth/recuperar/', Recuperar.as_view(), name='seg-02-recuperar'),
    path('auth/recuperar/confirmar/', ConfirmarRecuperacion.as_view(), name='seg-02-recuperar-confirmar'),
    # NUC-03 · Fincas del usuario, para el selector de finca de la pantalla
    path('nucleo/mis-fincas/', MisFincas.as_view(), name='nuc-03-mis-fincas'),
    # NUC-05 · Sube los registros capturados sin conexión en la app de campo
    path('sincronizacion/lote/', SincronizarLote.as_view(), name='nuc-05-sincronizar'),
    # Públicas (sin sesión): resuelven el código con una función de la base y nunca exponen otras fincas
    path('publico/trazabilidad/<str:codigo>/', TrazabilidadPublica.as_view(), name='vta-11-trazabilidad'),
    path('publico/certificados/<str:codigo>/', PorConstruirPublico.as_view(caso_de_uso='FOR-05', metodo='GET'), name='for-05-certificado'),
    # ADO-06: el adoptante sin cuenta sigue su árbol o animal con su enlace personal (límite de 60 por minuto)
    path('publico/adopcion/<str:enlace>/', FichaPorEnlace.as_view(), name='ado-06-ficha-publica'),
    # Webhook de la pasarela de pagos: valida la firma antes de tocar la base (hoy confirma las compras de ADO-02)
    path('pagos/webhook/', AvisoPago.as_view(), name='vta-07-webhook'),
]
