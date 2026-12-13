"""Facturación electrónica ante la DIAN (VTA-06) a través de un proveedor tecnológico.

Igual que la pasarela de pagos: el caso de uso habla con facturador() y no con un proveedor concreto. Mientras la finca
no tenga proveedor contratado se usa FacturadorSimulado, que acepta todo con un CUFE de prueba.
"""
import hashlib


class FacturadorSimulado:
    """Proveedor de mentiras para desarrollo y pruebas: acepta la factura y devuelve CUFE, XML y PDF de prueba."""

    proveedor = 'simulado'

    def emitir(self, factura):
        """Envía la factura. Devuelve {'estado': 'aceptada', 'cufe', 'xml_url', 'pdf_url'} o {'estado': 'rechazada', 'motivo'}."""
        # El CUFE real es un SHA-384 de los datos de la factura con la clave técnica de la resolución; este solo lo imita
        cufe = hashlib.sha384(f'{factura.prefijo}{factura.numero}{factura.total}{factura.fecha_emision.isoformat()}'.encode()).hexdigest()
        base = f'https://facturas.simuladas.local/{factura.prefijo}-{factura.numero}'
        return {'estado': 'aceptada', 'cufe': cufe, 'xml_url': f'{base}.xml', 'pdf_url': f'{base}.pdf'}

    def emitir_soporte(self, documento):
        """CMP-04: envía el documento soporte. Devuelve {'estado': 'aceptado', 'cuds', 'xml_url'} o {'estado': 'rechazado', 'motivo'}."""
        cuds = hashlib.sha384(f'{documento.prefijo}{documento.numero}{documento.total}{documento.fecha.isoformat()}'.encode()).hexdigest()
        return {'estado': 'aceptado', 'cuds': cuds, 'xml_url': f'https://facturas.simuladas.local/{documento.prefijo}-{documento.numero}.xml'}

    def emitir_nomina(self, documento):
        """NOM-08: envía el documento de nómina electrónica. Devuelve {'estado': 'aceptado', 'cune', 'xml_url'} o {'estado': 'rechazado', 'motivo'}."""
        cune = hashlib.sha384(f'NE{documento.id}{documento.liquidacion_id}{documento.tipo}'.encode()).hexdigest()
        return {'estado': 'aceptado', 'cune': cune, 'xml_url': f'https://facturas.simuladas.local/NE-{documento.id}.xml'}


def facturador():
    """El proveedor de facturación electrónica de la instalación."""
    # TODO(DIAN): con el proveedor tecnológico contratado (y la clave técnica de la resolución), crear su adaptador con
    # el mismo emitir() y elegirlo aquí según settings
    return FacturadorSimulado()
