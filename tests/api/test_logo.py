"""
Logo de la empresa en el PDF (docs/specs/pdf/01-logo-emisor.md).

- PNG y JPEG hasta 200 KB y 2000 px por lado; lo demás, 422 `logo_invalido`.
- Solo el administrador lo sube, ve y borra; `GET /empresa` dice `tiene_logo`.
- El PDF de una factura lo lleva; sin logo, el PDF queda como antes.
"""
from __future__ import annotations

import io

import pytest
from PIL import Image

from tests.conftest import RUT_EMISOR


def _imagen(formato: str = "PNG", tamano=(300, 100), ruido: bool = False) -> bytes:
    img = Image.new("RGB", tamano, (20, 60, 160))
    if ruido:
        img = Image.frombytes("RGB", tamano, __import__("os").urandom(tamano[0] * tamano[1] * 3))
    buf = io.BytesIO()
    img.save(buf, format=formato)
    return buf.getvalue()


def _subir(cliente, cabecera, contenido: bytes, nombre: str = "logo.png"):
    return cliente.put("/api/v1/empresa/logo", headers=cabecera,
                       files={"archivo": (nombre, io.BytesIO(contenido), "application/octet-stream")})


@pytest.fixture
def sin_logo(instancia, admin):
    from core import logo
    logo.borrar(RUT_EMISOR)
    yield instancia
    logo.borrar(RUT_EMISOR)


@pytest.mark.parametrize("formato,ext", [("PNG", "png"), ("JPEG", "jpg")])
def test_sube_png_y_jpeg(sin_logo, admin, formato, ext):
    r = _subir(sin_logo, admin, _imagen(formato))
    assert r.status_code == 200, r.text
    assert r.json()["logo"]["formato"] == ext
    assert sin_logo.get("/api/v1/empresa", headers=admin).json()["tiene_logo"] is True
    g = sin_logo.get("/api/v1/empresa/logo", headers=admin)
    assert g.status_code == 200 and g.headers["content-type"] == ("image/png" if ext == "png" else "image/jpeg")


def test_reemplazar_por_otro_formato_deja_uno_solo(sin_logo, admin):
    from core import logo
    assert _subir(sin_logo, admin, _imagen("PNG")).status_code == 200
    assert _subir(sin_logo, admin, _imagen("JPEG")).status_code == 200
    carpeta = logo.ruta(RUT_EMISOR).parent
    assert sorted(p.name for p in carpeta.glob(f"{RUT_EMISOR}.*")) == [f"{RUT_EMISOR}.jpg"]


@pytest.mark.parametrize("contenido", [
    _imagen("GIF"),                                 # formato no aceptado
    b"no soy una imagen",                           # corrupto
    _imagen("PNG")[:60],                            # truncado
    _imagen("PNG", (2100, 50)),                     # más de 2000 px
    _imagen("PNG", (400, 400), ruido=True),         # más de 200 KB
    b"",                                            # vacío
])
def test_logo_invalido_responde_422(sin_logo, admin, contenido):
    r = _subir(sin_logo, admin, contenido)
    assert r.status_code == 422, r.text
    assert r.json()["error"]["codigo"] == "logo_invalido"
    assert sin_logo.get("/api/v1/empresa", headers=admin).json()["tiene_logo"] is False


def test_solo_el_administrador(sin_logo, admin):
    from tests.api.test_autorizacion import _token
    cab = _token(sin_logo, admin, "logo")[0]
    assert _subir(sin_logo, cab, _imagen()).status_code == 403
    assert sin_logo.get("/api/v1/empresa/logo", headers=cab).status_code == 403
    assert sin_logo.delete("/api/v1/empresa/logo", headers=cab).status_code == 403


def test_borrar(sin_logo, admin):
    assert sin_logo.delete("/api/v1/empresa/logo", headers=admin).status_code == 404
    _subir(sin_logo, admin, _imagen())
    assert sin_logo.delete("/api/v1/empresa/logo", headers=admin).json() == {"borrado": True}
    assert sin_logo.get("/api/v1/empresa/logo", headers=admin).status_code == 404


def _imagenes_del_pdf(pdf: bytes) -> int:
    return pdf.count(b"/Subtype /Image")


def test_pdf_lleva_el_logo_solo_si_existe(sin_logo, admin, cuerpo):
    def emitir():
        r = sin_logo.post("/api/v1/dte/emitir", headers=admin, json={**cuerpo(), "enviar": False})
        assert r.status_code == 200, r.text
        pdf = sin_logo.get(f"/api/v1/dte/documentos/{r.json()['dte_id']}/pdf", headers=admin)
        assert pdf.status_code == 200
        return pdf.content
    sin = _imagenes_del_pdf(emitir())
    _subir(sin_logo, admin, _imagen())
    con = _imagenes_del_pdf(emitir())
    assert con == sin + 1
