"""Base de los serializers de todas las apps.

DRF solo deja opcionales algunos campos con valor por omisión en la base (db_default); los sí/no y los de opciones
(estado, canal, forma_pago...) los exigía, y cada caso de uso los soltaba con extra_kwargs. Aquí se resuelve una vez:
si la base pone el valor, la API no lo exige.
"""
from rest_framework import serializers


class ModeloSerializer(serializers.ModelSerializer):
    def build_standard_field(self, field_name, model_field):
        clase, kwargs = super().build_standard_field(field_name, model_field)
        if model_field.has_db_default():
            kwargs['required'] = False
        return clase, kwargs
