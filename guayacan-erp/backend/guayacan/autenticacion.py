"""Inicio de sesión (caso de uso SEG-01): entrega tokens JWT, pasando por el detector de ataques de la base.

CÓMO FUNCIONA
1. El frontend envía correo y contraseña a POST /api/v1/auth/token/.
2. Django comprueba la contraseña (cifrada con Argon2) con authenticate().
3. Cada intento, bueno o malo, se registra con la función de la base seguridad.registrar_intento(). La base
   decide si permite el ingreso o si bloquea la IP o la cuenta (fuerza bruta, relleno de credenciales, señuelos).
4. Si se permite, se devuelven dos tokens JWT:
   - acceso: dura 30 minutos y viaja en la cabecera Authorization de cada petición.
   - refresco: dura lo que la sesión (máximo 12 horas, regla de la base) y sirve para pedir un acceso nuevo.
   Ambos llevan la finca por defecto (predio_id), si el usuario es superusuario (su) y su sesión (sid).
5. La sesión vive en seguridad.sesion_usuario. Cada petición y cada refresco revisan que no esté revocada ni vencida
   (SEG-05: revocar o desactivar al usuario la corta en la siguiente petición, con 401).

POR QUÉ conservar_transaccion
Una respuesta 401 haría que contexto.py deshiciera la transacción, y el intento fallido se perdería; entonces
el detector nunca bloquearía a un atacante. Por eso esa respuesta marca conservar_transaccion = True.

QUÉ ES UN JWT
Un texto firmado por el servidor que dice «este es el usuario X». El servidor verifica la firma y, con el sid,
que la sesión siga abierta.
"""
from django.conf import settings
from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError as ErrorDjango
from django.core.mail import send_mail
from django.db import connection
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from rest_framework import serializers, status
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.serializers import TokenRefreshSerializer
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenRefreshView

from . import doble_factor
from .sesion import sesion_abierta

# Resultado que devuelve seguridad.registrar_intento() -> mensaje para la persona.
# Varios dicen lo mismo a propósito: no se le revela al atacante si acertó el correo o cayó en un señuelo.
MENSAJES = {
    'ip_bloqueada': 'Demasiados intentos desde esta red. Intente más tarde.',
    'ip_bloqueada_ahora': 'Demasiados intentos desde esta red. Intente más tarde.',
    'cuenta_bloqueada': 'La cuenta está bloqueada temporalmente.',
    'cuenta_bloqueada_ahora': 'La cuenta está bloqueada temporalmente.',
    'senuelo': 'Correo o contraseña incorrectos.',
    'rechazado': 'Correo o contraseña incorrectos.',
}


def ip_de(request):
    """IP de quien hace la petición. Detrás de Nginx la IP real llega en X-Forwarded-For (la primera de la lista)."""
    reenviada = request.META.get('HTTP_X_FORWARDED_FOR')
    return (reenviada.split(',')[0].strip() if reenviada else request.META.get('REMOTE_ADDR')) or '0.0.0.0'


def registrar_intento(correo, ip, exito, motivo, agente_usuario):
    """Registra el intento en la base y devuelve su decisión: 'permitido' o el motivo del rechazo."""
    with connection.cursor() as cur:
        # agente_usuario = navegador o app que hizo la petición (se recorta a 300 caracteres)
        cur.execute('select seguridad.registrar_intento(%s, %s::inet, %s, %s, %s)', [correo, ip, exito, motivo, agente_usuario[:300]])
        return cur.fetchone()[0]


def fincas_de(usuario_id):
    """Fincas a las que puede entrar el usuario, con su rol en cada una. NUC-08: es_practica avisa la finca de práctica
    (la app pinta la franja de color); la base la oculta si su modo_aprendiz está apagado."""
    with connection.cursor() as cur:
        cur.execute('select predio_id, nombre, rol, es_practica from nucleo.predios_del_usuario(%s)', [usuario_id])
        return [{'predio_id': p, 'nombre': n, 'rol': r, 'es_practica': e} for p, n, r, e in cur.fetchall()]


def requiere_doble_factor(usuario_id):
    """True si el rol del usuario exige doble factor (administrador y contador)."""
    with connection.cursor() as cur:
        cur.execute('select seguridad.requiere_doble_factor(%s)', [usuario_id])
        return bool(cur.fetchone()[0])


def emitir_tokens(usuario, predio_id, sesion_id=None):
    """Crea el par de tokens JWT con la finca por defecto, si es superusuario y la sesión (sid) que los respalda."""
    refresco = RefreshToken.for_user(usuario)
    refresco['predio_id'] = predio_id
    refresco['su'] = usuario.es_superusuario
    if sesion_id:
        refresco['sid'] = sesion_id
    acceso = refresco.access_token  # copia predio_id, su y sid
    return {'acceso': str(acceso), 'refresco': str(refresco)}


def crear_sesion(usuario_id, ip, agente_usuario, metodo):
    """SEG-01 paso 5 · Abre la sesión (12 horas, el máximo que deja la base) y devuelve su id. seguridad.validar_sesion()
    rechaza la cuenta o la IP bloqueada y la sesión sin doble factor de quien lo necesita."""
    with connection.cursor() as cur:
        cur.execute("insert into seguridad.sesion_usuario (usuario_id, metodo, ip, agente_usuario, vence_en) "
                    "values (%s, %s, %s::inet, %s, now() + interval '12 hours') returning id", [usuario_id, metodo, ip, agente_usuario[:300]])
        return cur.fetchone()[0]


class RefrescoSerializer(TokenRefreshSerializer):
    def validate(self, attrs):
        if not sesion_abierta(RefreshToken(attrs['refresh'])):
            raise AuthenticationFailed('La sesión se cerró: inicie sesión de nuevo', code='sesion_cerrada')
        return super().validate(attrs)


class Refresco(TokenRefreshView):
    """POST /api/v1/auth/token/refrescar/  ·  acceso nuevo mientras la sesión siga abierta."""

    serializer_class = RefrescoSerializer


class IngresoSerializer(serializers.Serializer):
    """Valida el cuerpo de la petición de ingreso."""
    correo = serializers.EmailField()
    contrasena = serializers.CharField(trim_whitespace=False)  # no se quitan espacios: podrían ser parte de la clave
    predio = serializers.IntegerField(required=False)          # opcional: finca con la que quiere entrar


class Ingreso(APIView):
    """POST /api/v1/auth/token/  ·  inicio de sesión."""

    permission_classes = [AllowAny]  # cualquiera puede intentar ingresar
    authentication_classes = []      # aquí todavía no hay token que leer

    def post(self, request):
        datos = IngresoSerializer(data=request.data)
        datos.is_valid(raise_exception=True)  # si faltan datos responde 400 automáticamente
        correo = datos.validated_data['correo'].lower()
        usuario = authenticate(request, correo=correo, password=datos.validated_data['contrasena'])
        exito = usuario is not None and usuario.is_active
        # La base decide el motivo del fallo (por eso se envía None) y si hay que bloquear
        resultado = registrar_intento(correo, ip_de(request), exito, None,
                                      request.META.get('HTTP_USER_AGENT', ''))
        if resultado != 'permitido':
            respuesta = Response({'codigo': resultado, 'detalle': MENSAJES.get(resultado, 'No se pudo iniciar sesión.')},
                                 status=status.HTTP_401_UNAUTHORIZED)
            respuesta.conservar_transaccion = True  # que el intento fallido quede guardado (ver docstring)
            return respuesta
        pedido = datos.validated_data.get('predio')
        if requiere_doble_factor(usuario.pk):
            # El doble factor es obligatorio en producción; en desarrollo (DEBUG) se puede omitir
            if getattr(settings, 'GUAYACAN_DOBLE_FACTOR_OBLIGATORIO', not settings.DEBUG):
                # SEG-01 paso 3: sin tokens todavía; el desafío prueba la contraseña durante 5 minutos
                return Response({'codigo': 'doble_factor_requerido', 'desafio': doble_factor.emitir_desafio(usuario.pk, pedido),
                                 'inscrito': doble_factor.tiene_totp(usuario.pk)})
            # shortcut: en desarrollo quien necesita doble factor y lo omite entra sin sesión (la base no le abre una sin
            # él), así que su token no se puede revocar; en producción siempre pasa por /auth/doble-factor/verificar/.
            return entregar(request, usuario, pedido, None)
        return entregar(request, usuario, pedido, 'contrasena')


def entregar(request, usuario, pedido, metodo):
    """SEG-01 paso 5 · Abre la sesión con ese método (None = sin sesión, ver arriba) y entrega los tokens y las fincas."""
    fincas = fincas_de(usuario.pk)
    ids = [f['predio_id'] for f in fincas]
    if pedido is not None and pedido not in ids and not usuario.es_superusuario:
        return Response({'codigo': 'finca_no_permitida'}, status=status.HTTP_403_FORBIDDEN)
    # Finca por defecto: la pedida o, si no pidió ninguna, la primera de su lista
    predio = pedido if pedido is not None else (ids[0] if ids else None)
    with connection.cursor() as cur:
        cur.execute('update nucleo.usuario set ultimo_ingreso = now() where id = %s', [usuario.pk])
    sesion = metodo and crear_sesion(usuario.pk, ip_de(request), request.META.get('HTTP_USER_AGENT', ''), metodo)
    return Response({**emitir_tokens(usuario, predio, sesion), 'predio_id': predio, 'fincas': fincas})


def _rechazo(request, usuario, codigo, detalle):
    """4a: un código inválido cuenta como intento fallido para el detector de ataques (y queda guardado)."""
    registrar_intento(usuario.correo, ip_de(request), False, 'segundo_factor', request.META.get('HTTP_USER_AGENT', ''))
    respuesta = Response({'codigo': codigo, 'detalle': detalle}, status=status.HTTP_401_UNAUTHORIZED)
    respuesta.conservar_transaccion = True
    return respuesta


class DobleFactorSerializer(serializers.Serializer):
    desafio = serializers.CharField()
    codigo = serializers.CharField(required=False, max_length=12)
    inscripcion = serializers.CharField(required=False)
    nombre = serializers.CharField(required=False, max_length=60, default='Celular')


def _usuario_del_desafio(desafio):
    leido = doble_factor.leer_desafio(desafio)
    if not leido:
        return None, None
    usuario = get_user_model().objects.filter(pk=leido[0], is_active=True).first()
    return usuario, leido[1]


class VerificarDobleFactor(APIView):
    """SEG-01 paso 4 · POST /api/v1/auth/doble-factor/verificar/ {desafio, codigo}: con el código de la app (o uno de
    respaldo) abre la sesión con método doble_factor y entrega los tokens."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        datos = DobleFactorSerializer(data=request.data)
        datos.is_valid(raise_exception=True)
        usuario, pedido = _usuario_del_desafio(datos.validated_data['desafio'])
        if not usuario:
            return Response({'codigo': 'desafio_invalido', 'detalle': 'Inicie sesión de nuevo.'}, status=status.HTTP_401_UNAUTHORIZED)
        if not doble_factor.verificar_codigo(usuario.pk, datos.validated_data.get('codigo') or ''):
            return _rechazo(request, usuario, 'codigo_invalido', 'El código no es válido.')
        return entregar(request, usuario, pedido, 'doble_factor')


class InscribirDobleFactor(APIView):
    """SEG-02 · POST /api/v1/auth/doble-factor/inscribir/ {desafio}: secreto y URI para el QR; luego {desafio,
    inscripcion, codigo}: guarda el factor, entrega 10 códigos de respaldo (una sola vez) y abre la sesión."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        datos = DobleFactorSerializer(data=request.data)
        datos.is_valid(raise_exception=True)
        usuario, pedido = _usuario_del_desafio(datos.validated_data['desafio'])
        if not usuario:
            return Response({'codigo': 'desafio_invalido', 'detalle': 'Inicie sesión de nuevo.'}, status=status.HTTP_401_UNAUTHORIZED)
        if doble_factor.tiene_totp(usuario.pk):
            return Response({'codigo': 'ya_inscrito', 'detalle': 'Ya tiene doble factor: use /verificar/.'}, status=status.HTTP_409_CONFLICT)
        if 'inscripcion' not in datos.validated_data:
            return Response(doble_factor.nueva_inscripcion(usuario.pk, usuario.correo))
        respaldo = doble_factor.confirmar_inscripcion(usuario.pk, datos.validated_data['inscripcion'],
                                                      datos.validated_data.get('codigo') or '', datos.validated_data['nombre'])
        if respaldo is None:
            return _rechazo(request, usuario, 'codigo_invalido', 'El código no es válido; revise la hora del celular y repita.')
        respuesta = entregar(request, usuario, pedido, 'doble_factor')
        respuesta.data['codigos_respaldo'] = respaldo
        return respuesta


class MisFincas(APIView):
    """GET /api/v1/nucleo/mis-fincas/  ·  NUC-08: fincas del usuario para el selector de finca (cabecera X-Predio)."""

    def get(self, request):
        return Response(fincas_de(request.user.pk))


class RecuperarSerializer(serializers.Serializer):
    correo = serializers.EmailField()


class ConfirmarRecuperacionSerializer(serializers.Serializer):
    usuario = serializers.CharField()  # el id de la persona como viene en el enlace (base64)
    token = serializers.CharField()
    contrasena = serializers.CharField(trim_whitespace=False)


class Recuperar(APIView):
    """SEG-02 paso 4 · POST /api/v1/auth/recuperar/ {correo}: envía al correo el enlace para fijar una contraseña nueva
    (vale 30 minutos). 4a: responde lo mismo exista o no la cuenta. También sirve para la primera contraseña de quien
    creó el administrador (NUC-02)."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        datos = RecuperarSerializer(data=request.data)
        datos.is_valid(raise_exception=True)
        usuario = get_user_model().objects.filter(correo=datos.validated_data['correo'].lower(), is_active=True).first()
        if usuario:
            enlace = (f'{settings.URL_FRONTEND}/recuperar?usuario={urlsafe_base64_encode(force_bytes(usuario.pk))}'
                      f'&token={default_token_generator.make_token(usuario)}')
            send_mail('GuayacanERP: fije su contraseña',
                      f'Para fijar su contraseña abra este enlace (vale 30 minutos):\n{enlace}\n\nSi no lo pidió, ignore este correo.',
                      None, [usuario.correo])
        return Response({'detalle': 'Si el correo está registrado, le llegará un enlace para fijar la contraseña'})


class ConfirmarRecuperacion(APIView):
    """SEG-02 paso 5 · POST /api/v1/auth/recuperar/confirmar/ {usuario, token, contrasena}: guarda la contraseña nueva y
    cierra todas las sesiones de la persona. El enlace sirve una sola vez: deja de valer al cambiar la contraseña."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        datos = ConfirmarRecuperacionSerializer(data=request.data)
        datos.is_valid(raise_exception=True)
        try:
            usuario = get_user_model().objects.get(pk=int(urlsafe_base64_decode(datos.validated_data['usuario'])), is_active=True)
        except (ValueError, TypeError, get_user_model().DoesNotExist):
            usuario = None
        if usuario is None or not default_token_generator.check_token(usuario, datos.validated_data['token']):
            return Response({'codigo': 'enlace_invalido', 'detalle': 'El enlace no es válido o ya venció: pida uno nuevo'},
                            status=status.HTTP_400_BAD_REQUEST)
        try:
            validate_password(datos.validated_data['contrasena'], usuario)
        except ErrorDjango as exc:
            return Response({'contrasena': exc.messages}, status=status.HTTP_400_BAD_REQUEST)
        usuario.set_password(datos.validated_data['contrasena'])
        usuario.save(update_fields=['password'])
        with connection.cursor() as cur:
            cur.execute('select seguridad.revocar_sesiones(%s, %s)', [usuario.pk, 'cambio de contraseña'])
        return Response({'detalle': 'Contraseña guardada. Inicie sesión de nuevo'})
