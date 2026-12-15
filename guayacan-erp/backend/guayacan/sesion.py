"""SEG-01 y SEG-05 · Autenticación de la API: el JWT debe ser de una sesión abierta (seguridad.sesion_usuario).

Va en un módulo aparte de autenticacion.py porque Django REST Framework carga esta clase mientras importa sus propias
vistas: si este archivo importara APIView habría una importación circular.
"""
from django.db import connection
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.authentication import JWTAuthentication


def sesion_abierta(token):
    """El token sin sid no tiene sesión que revisar (ver Ingreso); con sid, la sesión debe seguir abierta."""
    sid = token.get('sid')
    if not sid:
        return True
    with connection.cursor() as cur:
        cur.execute('select exists (select 1 from seguridad.sesion_usuario where id = %s and revocada_en is null and vence_en > now())', [sid])
        return cur.fetchone()[0]


class JWTConSesion(JWTAuthentication):
    """Autenticación de la API (settings): el JWT válido de una sesión revocada o vencida responde 401."""

    def get_validated_token(self, raw_token):
        token = super().get_validated_token(raw_token)
        if not sesion_abierta(token):
            raise AuthenticationFailed('La sesión se cerró: inicie sesión de nuevo', code='sesion_cerrada')
        return token
