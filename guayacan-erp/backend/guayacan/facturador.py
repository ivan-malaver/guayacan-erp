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


def facturador():
    """El proveedor de facturación electrónica de la instalación."""
    # TODO(DIAN): con el proveedor tecnológico contratado (y la clave técnica de la resolución), crear su adaptador con
    # el mismo emitir() y elegirlo aquí según settings
    return FacturadorSimulado()
