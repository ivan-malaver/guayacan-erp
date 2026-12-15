"""SEG-01 y SEG-02 · Doble factor con códigos TOTP (la app del celular: Google Authenticator, Microsoft Authenticator...).

CÓMO FUNCIONA
1. Quien lo necesita (administrador, contador, superusuario) escribe correo y contraseña; el ingreso no le entrega tokens
   sino un «desafío» firmado que vale 5 minutos y prueba que la contraseña fue correcta.
2. Si aún no tiene factor, lo inscribe (SEG-02): el servidor crea el secreto, lo muestra como QR (otpauth://) y lo
   guarda solo cuando la persona confirma con un primer código. Entrega 10 códigos de respaldo, una sola vez.
3. Con el desafío y el código de 6 dígitos (o uno de respaldo, que se gasta) se abre la sesión con método doble_factor.

QUÉ SE GUARDA (seguridad.factor_autenticacion.secreto_ref)
- TOTP: el secreto cifrado con Fernet (clave GUAYACAN_CLAVE_SECRETOS del .env). Sin esa clave no se puede leer; si se
  pierde, todos deben inscribir de nuevo su doble factor.
- Código de respaldo: solo su huella Argon2, como una contraseña.
"""
import secrets

import pyotp
from cryptography.fernet import Fernet
from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.core import signing
from django.db import connection

SAL_DESAFIO, SAL_INSCRIPCION = 'guayacan.doble-factor', 'guayacan.doble-factor.inscripcion'
VIGENCIA = 300  # segundos que vale un desafío o una inscripción a medias
EMISOR = 'GuayacanERP'
CODIGOS_RESPALDO = 10


def cifrar(texto):
    return Fernet(settings.GUAYACAN_CLAVE_SECRETOS).encrypt(texto.encode()).decode()


def descifrar(texto):
    return Fernet(settings.GUAYACAN_CLAVE_SECRETOS).decrypt(texto.encode()).decode()


def emitir_desafio(usuario_id, predio):
    """Prueba firmada de que la contraseña fue correcta; lleva la finca pedida para entregarla después."""
    return signing.dumps({'u': usuario_id, 'p': predio}, salt=SAL_DESAFIO)


def leer_desafio(desafio):
    """(usuario_id, finca pedida) o None si el desafío es falso o pasaron más de 5 minutos."""
    try:
        datos = signing.loads(desafio, salt=SAL_DESAFIO, max_age=VIGENCIA)
    except signing.BadSignature:  # también cubre el vencido (SignatureExpired)
        return None
    return datos['u'], datos['p']


def tiene_totp(usuario_id):
    with connection.cursor() as cur:
        cur.execute("select exists (select 1 from seguridad.factor_autenticacion where usuario_id = %s and tipo = 'totp' and activo)",
                    [usuario_id])
        return cur.fetchone()[0]


def nueva_inscripcion(usuario_id, correo):
    """SEG-02 paso 1: secreto nuevo (160 bits), su URI para el QR y la inscripción firmada que lo lleva cifrado."""
    secreto = pyotp.random_base32(32)
    inscripcion = signing.dumps({'u': usuario_id, 's': cifrar(secreto)}, salt=SAL_INSCRIPCION)
    return {'secreto': secreto, 'uri': pyotp.TOTP(secreto).provisioning_uri(name=correo, issuer_name=EMISOR), 'inscripcion': inscripcion}


def confirmar_inscripcion(usuario_id, inscripcion, codigo, nombre):
    """SEG-02 pasos 2 y 3: con un primer código válido guarda el factor y devuelve los códigos de respaldo (una sola vez);
    None si la inscripción no es de este usuario, venció o el código no corresponde (2a: se repite el paso)."""
    try:
        datos = signing.loads(inscripcion, salt=SAL_INSCRIPCION, max_age=VIGENCIA)
    except signing.BadSignature:
        return None
    if datos['u'] != usuario_id or not pyotp.TOTP(descifrar(datos['s'])).verify(codigo, valid_window=1):
        return None
    respaldo = [f'{secrets.randbelow(10**8):08d}' for _ in range(CODIGOS_RESPALDO)]
    with connection.cursor() as cur:
        cur.execute("insert into seguridad.factor_autenticacion (usuario_id, tipo, nombre, secreto_ref) values (%s, 'totp', %s, %s)",
                    [usuario_id, nombre, datos['s']])
        cur.executemany("insert into seguridad.factor_autenticacion (usuario_id, tipo, nombre, secreto_ref) "
                        "values (%s, 'codigo_respaldo', 'Código de respaldo', %s)", [[usuario_id, make_password(c)] for c in respaldo])
    return respaldo


def verificar_codigo(usuario_id, codigo):
    """SEG-01 paso 4: True si el código es el TOTP vigente (con un paso de tolerancia por el reloj del celular) o un código
    de respaldo sin usar, que queda gastado."""
    codigo = codigo.replace(' ', '')
    with connection.cursor() as cur:
        cur.execute("select id, tipo, secreto_ref from seguridad.factor_autenticacion where usuario_id = %s and activo "
                    "and tipo in ('totp', 'codigo_respaldo') order by tipo desc", [usuario_id])
        for id_, tipo, ref in cur.fetchall():
            if tipo == 'totp' and pyotp.TOTP(descifrar(ref)).verify(codigo, valid_window=1) or \
               tipo == 'codigo_respaldo' and check_password(codigo, ref):
                cur.execute('update seguridad.factor_autenticacion set ultimo_uso = now(), activo = (tipo = %s) where id = %s',
                            ['totp', id_])
                return True
    return False
