"""Tablas que llena la base (cálculos, cierres, huellas): la API solo las deja leer."""
import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from rest_framework.test import APIClient

from guayacan.autenticacion import emitir_tokens


@pytest.mark.parametrize('ruta', ['/api/v1/nomina/liquidaciones/', '/api/v1/nomina/provisiones-prestacion/',
                                  '/api/v1/finanzas/estados-financiero/', '/api/v1/finanzas/valores-indicador/',
                                  '/api/v1/comercial/huellas-trazabilidad/', '/api/v1/activos/depreciaciones/'])
def test_tablas_que_llena_la_base_son_de_solo_lectura(en_finca, ruta):
    """Liquidaciones, provisiones, estados congelados, indicadores, huellas y depreciaciones los calcula la base."""
    with connection.cursor() as cur:
        cur.execute('select u.id, f.predio_id from nucleo.usuario u cross join lateral nucleo.predios_del_usuario(u.id) f order by 2, 1 limit 1')
        usuario_id, predio_id = cur.fetchone()
    en_finca(predio=predio_id, usuario=usuario_id)
    cliente = APIClient()
    cliente.credentials(HTTP_AUTHORIZATION=f"Bearer {emitir_tokens(get_user_model().objects.get(pk=usuario_id), predio_id)['acceso']}")
    assert cliente.get(ruta).status_code == 200
    assert cliente.post(ruta, {}, format='json').status_code == 405
