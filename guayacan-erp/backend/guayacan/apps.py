"""Registro del paquete «guayacan» como app de Django (necesario para que Django encuentre sus tareas y pruebas)."""
from django.apps import AppConfig


class GuayacanConfig(AppConfig):
    name = 'guayacan'                     # ruta del paquete: backend/guayacan
    verbose_name = 'Núcleo transversal'   # nombre visible

    def ready(self):
        from django.db.backends.signals import connection_created
        connection_created.connect(_leer_horas_con_su_desfase)


def _leer_horas_con_su_desfase(sender, connection, **kwargs):
    """Django lee cada timestamptz como si la sesión estuviera en UTC (le cambia la zona sin convertir), pero
    contexto.fijar pone la sesión en la hora de Colombia: sin esto toda hora leída quedaría corrida 5 horas. El
    lector propio de psycopg respeta el desfase que trae cada valor."""
    if connection.vendor == 'postgresql':
        from psycopg.types.datetime import TimestamptzLoader

        # timezone: Django lo compara en cada cursor y, si no coincide, vuelve a poner su lector
        lector = type('LectorConDesfase', (TimestamptzLoader,), {'timezone': connection.timezone})
        connection.connection.adapters.register_loader('timestamptz', lector)
