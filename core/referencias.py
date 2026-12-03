"""
core/referencias.py — Qué documentos puede citar un DTE en `<Referencia>` (spec
docs/specs/emision/01-referencias-oc-hes.md).

Fuente: *Formato de Documentos Tributarios Electrónicos* del SII, versión 2.5 (2026-02), sección
"E.- Información de referencia", campo `TpoDocRef`:

- un código **numérico** debe estar en la tabla de abajo (tributarios y no tributarios del rango
  800);
- un código **alfabético** (1 a 3 letras) "no tiene validación": el contribuyente lo usa para
  documentos no tributarios distintos de los de la tabla, como la HES (hoja de entrada de
  servicios), que no tiene código oficial.

`FolioRef` puede ser alfanumérico solo para documentos no tributarios. `CodRef` (1 anula, 2 corrige
texto, 3 corrige montos) es de las notas de crédito y débito que corrigen otro documento.
"""
from __future__ import annotations

from typing import Union

# Documentos tributarios que se pueden referenciar (papel y electrónicos).
TRIBUTARIOS = {
    30: "Factura", 32: "Factura no afecta o exenta", 35: "Boleta", 38: "Boleta exenta",
    45: "Factura de compra", 48: "Comprobante de pago electrónico", 55: "Nota de débito",
    60: "Nota de crédito", 103: "Liquidación", 40: "Liquidación factura",
    43: "Liquidación factura electrónica", 33: "Factura electrónica",
    34: "Factura no afecta o exenta electrónica", 39: "Boleta electrónica",
    41: "Boleta exenta electrónica", 46: "Factura de compra electrónica",
    56: "Nota de débito electrónica", 61: "Nota de crédito electrónica", 50: "Guía de despacho",
    52: "Guía de despacho electrónica", 110: "Factura de exportación electrónica",
    111: "Nota de débito de exportación electrónica", 112: "Nota de crédito de exportación electrónica",
}

# Documentos no tributarios del rango 800.
NO_TRIBUTARIOS = {
    801: "Orden de compra", 802: "Nota de pedido", 803: "Contrato", 804: "Resolución",
    805: "Proceso ChileCompra", 806: "Ficha ChileCompra", 807: "DUS",
    808: "B/L (conocimiento de embarque)", 809: "AWB (air waybill)", 810: "MIC/DTA",
    811: "Carta de porte", 812: "Resolución del SNA (servicios de exportación)", 813: "Pasaporte",
    814: "Certificado de depósito Bolsa Prod. Chile", 815: "Vale de prenda Bolsa Prod. Chile",
    820: "Registro de acuerdos con plazo de pago excepcional", 821: "Georreferencia predio",
    822: "Rol avalúo predio", 823: "Plan de manejo CONAF",
}

# Nombres de uso común para códigos alfabéticos (sin validación del SII; solo para el PDF).
ALFABETICOS_CONOCIDOS = {"HES": "HES (hoja de entrada de servicios)", "HEM": "HEM (hoja de entrada de materiales)"}

FOLIO_MAXIMO = 18


def normalizar_tipo(valor: Union[int, str]) -> Union[int, str]:
    """`TpoDocRef` válido: un número de la tabla (como entero) o 1 a 3 letras (en mayúsculas).
    Lanza `ValueError` con el motivo si no lo es."""
    if isinstance(valor, bool):
        raise ValueError("tipo_doc_ref debe ser un código del SII o de 1 a 3 letras")
    if isinstance(valor, int):
        codigo = valor
    else:
        texto = str(valor).strip()
        if texto.isdigit():
            codigo = int(texto)
        elif texto.isascii() and texto.isalpha() and 1 <= len(texto) <= 3:
            return texto.upper()
        else:
            raise ValueError("tipo_doc_ref debe ser un código numérico del SII (ej: 33, 801) "
                             "o de 1 a 3 letras para otro documento (ej: HES)")
    if codigo not in TRIBUTARIOS and codigo not in NO_TRIBUTARIOS:
        raise ValueError(f"tipo_doc_ref {codigo} no está en la tabla del SII. Usa un código tributario, "
                         "uno del rango 800 (801 orden de compra, 802 nota de pedido, 803 contrato…) "
                         "o de 1 a 3 letras (ej: HES)")
    return codigo


def es_tributario(tipo: Union[int, str]) -> bool:
    return isinstance(tipo, int) and tipo in TRIBUTARIOS


def normalizar_folio(folio: Union[int, str], tipo: Union[int, str]) -> Union[int, str]:
    """`FolioRef`: número para un documento tributario; texto de hasta 18 para los demás. Un
    entero se conserva entero (la huella de idempotencia no cambia)."""
    if isinstance(folio, bool):
        raise ValueError("folio_ref inválido")
    if isinstance(folio, int):
        if folio < 0 or len(str(folio)) > FOLIO_MAXIMO:
            raise ValueError(f"folio_ref debe ser un número positivo de hasta {FOLIO_MAXIMO} dígitos")
        return folio
    texto = str(folio).strip()
    if not 1 <= len(texto) <= FOLIO_MAXIMO:
        raise ValueError(f"folio_ref debe tener entre 1 y {FOLIO_MAXIMO} caracteres")
    if es_tributario(tipo):
        if not texto.isdigit():
            raise ValueError("folio_ref de un documento tributario debe ser numérico")
        return int(texto)
    return texto


def nombre(tipo: Union[int, str]) -> str:
    """Nombre legible del documento referenciado (para el PDF)."""
    if isinstance(tipo, int):
        return TRIBUTARIOS.get(tipo) or NO_TRIBUTARIOS.get(tipo) or f"documento tipo {tipo}"
    return ALFABETICOS_CONOCIDOS.get(tipo, tipo)
