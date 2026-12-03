"""
Referencias a documentos no tributarios: orden de compra, HES… (docs/specs/emision/
01-referencias-oc-hes.md). Fuente de las reglas: Formato DTE del SII v2.5, sección
"Información de referencia".

- `tipo_doc_ref`: código numérico de la tabla del SII o 1 a 3 letras (sin validación del SII).
- `folio_ref`: alfanumérico solo para documentos no tributarios.
- `CodRef` solo en notas que corrigen un documento tributario (sin él, 1 como antes); nunca en
  una OC o HES.
- Lo emitido valida contra el XSD (la emisión lo exige) y los datos inválidos responden 422 sin
  gastar folio.
"""
from __future__ import annotations

import base64
import hashlib
import json
from datetime import date

import pytest
from lxml import etree
from pydantic import ValidationError

from core.dte import DTEInput, ReferenciaModel
from tests.conftest import folio_siguiente

NS = {"s": "http://www.sii.cl/SiiDte"}
OC = {"numero_linea": 1, "tipo_doc_ref": "801", "folio_ref": "4500012345-A", "fecha_doc_ref": "2026-11-20",
      "razon_ref": "OC cliente"}
HES = {"numero_linea": 2, "tipo_doc_ref": "hes", "folio_ref": "1000234", "fecha_doc_ref": "2026-11-25"}


def _ref(**k) -> ReferenciaModel:
    base = {"numero_linea": 1, "tipo_doc_ref": 33, "folio_ref": 10, "fecha_doc_ref": date(2026, 11, 1)}
    return ReferenciaModel(**{**base, **k})


# ---------------------------------------------------------------------------------------------
# Modelo
# ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("entrada,esperado", [(33, 33), ("33", 33), (801, 801), ("802", 802), ("823", 823),
                                              ("hes", "HES"), ("HEM", "HEM"), ("Ab", "AB")])
def test_tipo_valido_se_normaliza(entrada, esperado):
    assert _ref(tipo_doc_ref=entrada, folio_ref="X1" if not str(esperado).isdigit() or int(esperado) >= 800 else 10
                ).tipo_doc_ref == esperado


@pytest.mark.parametrize("entrada", [999, "799", "HESS", "H-1", "", "Ñ", True])
def test_tipo_fuera_de_la_tabla_es_invalido(entrada):
    with pytest.raises(ValidationError):
        _ref(tipo_doc_ref=entrada)


def test_folio_alfanumerico_solo_si_no_es_tributario():
    assert _ref(tipo_doc_ref=801, folio_ref="4500012345-A").folio_ref == "4500012345-A"
    assert _ref(tipo_doc_ref=33, folio_ref="123").folio_ref == 123
    assert _ref(tipo_doc_ref=33, folio_ref=123).folio_ref == 123
    with pytest.raises(ValidationError):
        _ref(tipo_doc_ref=33, folio_ref="A123")
    with pytest.raises(ValidationError):
        _ref(tipo_doc_ref=801, folio_ref="1" * 19)


def test_codref_no_va_en_una_referencia_no_tributaria():
    with pytest.raises(ValidationError):
        _ref(tipo_doc_ref=801, folio_ref="1", codigo_ref=1)
    with pytest.raises(ValidationError):
        _ref(tipo_doc_ref="HES", folio_ref="1", codigo_ref=3)


def test_codref_efectivo():
    assert _ref().codigo_efectivo(61) == 1                    # nota sin código: anula, como antes
    assert _ref(codigo_ref=3).codigo_efectivo(56) == 3
    assert _ref(tipo_doc_ref=52).codigo_efectivo(33) is None  # factura que cita su guía: sin CodRef
    assert _ref(tipo_doc_ref=801, folio_ref="9").codigo_efectivo(61) is None


def test_huella_de_una_referencia_numerica_no_cambia():
    """Lo emitido antes de esta spec, reintentado con el mismo JSON, da la misma huella."""
    from core.servicios.emision import _huella
    dte = DTEInput.model_validate({
        "tipo_dte": 61, "emisor": {"rut": "77777777-7", "razon_social": "EMPRESA DEMO SPA", "giro": "Cafeteria",
                                   "codigo_actividad": 561000, "direccion": "Calle 1", "comuna": "Santiago",
                                   "ciudad": "Santiago"},
        "receptor": {"rut": "76111111-6", "razon_social": "CLIENTE DEMO LTDA"},
        "items": [{"numero_linea": 1, "nombre": "x", "cantidad": 1, "precio_unitario": 100}],
        "referencias": [{"numero_linea": 1, "tipo_doc_ref": 33, "folio_ref": 7, "fecha_doc_ref": "2026-11-01"}]})
    dump = dte.model_dump(mode="json", exclude_unset=True, exclude={"folio"})
    # Antes, `tipo_doc_ref` era el enum TipoDTE y `folio_ref` un int: los dos salían como enteros.
    assert dump["referencias"] == [{"numero_linea": 1, "tipo_doc_ref": 33, "folio_ref": 7, "fecha_doc_ref": "2026-11-01"}]
    texto = json.dumps(dump, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    assert _huella(dte) == hashlib.sha256(texto.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------------------------
# Emisión
# ---------------------------------------------------------------------------------------------
def _referencias_xml(respuesta: dict) -> list[dict]:
    sobre = etree.fromstring(base64.b64decode(respuesta["xml_envio_b64"]))
    return [{hijo.tag.split("}")[1]: hijo.text for hijo in ref}
            for ref in sobre.iterfind(".//s:Documento/s:Referencia", NS)]


def test_factura_con_oc_y_hes_valida_el_xsd_y_no_lleva_codref(instancia, admin, cuerpo):
    r = instancia.post("/api/v1/dte/emitir", headers=admin, json={**cuerpo(referencias=[OC, HES]), "enviar": False})
    assert r.status_code == 200, r.text                      # la emisión exige el XSD
    refs = _referencias_xml(r.json())
    assert refs == [
        {"NroLinRef": "1", "TpoDocRef": "801", "FolioRef": "4500012345-A", "FchRef": "2026-11-20", "RazonRef": "OC cliente"},
        {"NroLinRef": "2", "TpoDocRef": "HES", "FolioRef": "1000234", "FchRef": "2026-11-25"},
    ]
    pdf = instancia.get(f"/api/v1/dte/documentos/{r.json()['dte_id']}/pdf", headers=admin)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")


def test_nota_de_credito_sin_codigo_sigue_anulando(instancia, admin, cuerpo):
    j = instancia.post("/api/v1/dte/emitir", headers=admin, json={**cuerpo(), "enviar": False}).json()
    nc = cuerpo(tipo=61, referencias=[{"numero_linea": 1, "tipo_doc_ref": 33, "folio_ref": j["folio"],
                                       "fecha_doc_ref": date.today().isoformat(), "razon_ref": "Anula"},
                                      {**OC, "numero_linea": 2}])
    r = instancia.post("/api/v1/dte/emitir", headers=admin, json={**nc, "enviar": False})
    assert r.status_code == 200, r.text
    refs = _referencias_xml(r.json())
    assert refs[0]["CodRef"] == "1" and "CodRef" not in refs[1]


@pytest.mark.parametrize("ref", [{**OC, "codigo_ref": 1}, {**OC, "tipo_doc_ref": "799"},
                                 {**OC, "tipo_doc_ref": 33, "folio_ref": "A-1"}])
def test_referencia_invalida_responde_422_sin_gastar_folio(instancia, admin, cuerpo, ref):
    antes = folio_siguiente()
    r = instancia.post("/api/v1/dte/emitir", headers=admin, json={**cuerpo(referencias=[ref]), "enviar": False})
    assert r.status_code == 422, r.text
    assert folio_siguiente() == antes


def test_xml_con_oc_y_hes_se_lee_de_vuelta(instancia, admin, cuerpo):
    from core.dte_xml import documento_desde_xml
    r = instancia.post("/api/v1/dte/emitir", headers=admin, json={**cuerpo(referencias=[OC, HES]), "enviar": False})
    xml = base64.b64decode(r.json()["xml_envio_b64"])
    refs = documento_desde_xml(xml)[0].referencias
    assert [(x.tipo_doc_ref, x.folio_ref, x.codigo_ref) for x in refs] == [(801, "4500012345-A", None),
                                                                           ("HES", "1000234", None)]
