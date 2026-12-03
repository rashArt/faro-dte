"""
core/logo.py — El logo de la empresa para el PDF (spec docs/specs/pdf/01-logo-emisor.md).

Un logo por empresa, como archivo en `storage/logos/<rut>.png` o `.jpg` (una instancia atiende a
una empresa: el RUT basta, sin columna en la base). Se valida el contenido con Pillow, no la
extensión: PNG o JPEG, hasta `MAX_BYTES` y `MAX_LADO` px por lado.
"""
from __future__ import annotations

import io
from pathlib import Path
from typing import Optional

from core.config import settings
from core.errors import ValidacionError

MAX_BYTES = 200 * 1024
MAX_LADO = 2000
FORMATOS = {"PNG": "png", "JPEG": "jpg"}


def _carpeta() -> Path:
    return Path(settings.storage_path) / "logos"


def _invalido(motivo: str) -> ValidacionError:
    return ValidacionError(f"Logo inválido: {motivo}", codigo="logo_invalido")


def validar(contenido: bytes) -> dict:
    """Formato y medidas del logo; lanza 422 `logo_invalido` con el motivo si no sirve."""
    if not contenido:
        raise _invalido("el archivo está vacío.")
    if len(contenido) > MAX_BYTES:
        raise _invalido(f"pesa {len(contenido) // 1024} KB y el máximo es {MAX_BYTES // 1024} KB.")
    from PIL import Image, UnidentifiedImageError
    try:
        with Image.open(io.BytesIO(contenido)) as img:
            formato, (ancho, alto) = img.format, img.size
            img.verify()
        with Image.open(io.BytesIO(contenido)) as img:
            img.load()   # `verify` no decodifica los píxeles: esto detecta un archivo truncado
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as e:
        raise _invalido("no es una imagen PNG o JPEG legible.") from e
    if formato not in FORMATOS:
        raise _invalido(f"formato {formato}; se aceptan PNG y JPEG.")
    if ancho > MAX_LADO or alto > MAX_LADO:
        raise _invalido(f"mide {ancho} × {alto} px y el máximo es {MAX_LADO} px por lado.")
    return {"formato": FORMATOS[formato], "ancho": ancho, "alto": alto, "bytes": len(contenido)}


def guardar(rut: str, contenido: bytes) -> dict:
    """Guarda el logo de la empresa (reemplaza el anterior, aunque sea de otro formato)."""
    info = validar(contenido)
    carpeta = _carpeta()
    carpeta.mkdir(parents=True, exist_ok=True)
    destino = carpeta / f"{rut}.{info['formato']}"
    temporal = destino.with_suffix(destino.suffix + ".tmp")
    temporal.write_bytes(contenido)
    temporal.replace(destino)
    for ext in FORMATOS.values():
        otro = carpeta / f"{rut}.{ext}"
        if otro != destino and otro.exists():
            otro.unlink()
    return info


def ruta(rut: Optional[str]) -> Optional[Path]:
    """El archivo del logo de `rut`, o None si no tiene."""
    if not rut:
        return None
    for ext in FORMATOS.values():
        p = _carpeta() / f"{rut}.{ext}"
        if p.is_file():
            return p
    return None


def borrar(rut: str) -> bool:
    p = ruta(rut)
    if p is None:
        return False
    p.unlink()
    return True
