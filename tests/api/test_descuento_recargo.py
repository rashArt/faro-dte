"""
Descuento y recargo global, `DscRcgGlobal` (docs/specs/emision/02-descuento-recargo-global.md).

- Cálculo de SIPSO: cada entrada sobre el subtotal (no en cascada), half-up, IVA después.
- XML: un `DscRcgGlobal` por entrada entre `Detalle` y `Referencia`; `IndExeDR=1` si afecta a
  exentos. Cada tipo que lo acepta (33, 34, 52, 56, 61) se emite y valida contra el XSD (la
  emisión lo exige).
- Solo los casos de la spec: boletas, ítems mezclados, valores fuera de formato o neto ≤ 0 son
  422 sin gastar folio.
- `previsualizar` y `emitir` dan los mismos totales; el XML se lee de vuelta con sus totales.
"""
from __future__ import annotations

import base64
from datetime import date

import pytest
from lxml import etree
from pydantic import ValidationError

from core.dte import DTEInput, calcular_totales, totales_de
from tests.api.test_envio import negocio  # noqa: F401
from tests.conftest import FIXTURES, RUT_EMISOR, RUT_RECEPTOR, folio_siguiente

NS = {"s": "http://www.sii.cl/SiiDte"}
DESC_10 = {"tipo": "D", "glosa": "Descuento comercial", "tipo_valor": "%", "valor": 10}
REC_25000 = {"tipo": "R", "glosa": "Recargo por urgencia", "tipo_valor": "$", "valor": 25000}
EMISOR = {"rut": RUT_EMISOR, "razon_social": "EMPRESA DEMO SPA", "giro": "Cafeteria", "codigo_actividad": 561000,
          "direccion": "Calle Ficticia 123", "comuna": "Santiago", "ciudad": "Santiago"}
ITEMS_100K = [{"numero_linea": 1, "nombre": "Servicio", "cantidad": 1, "precio_unitario": 100000}]
RECEPTOR = {"rut": RUT_RECEPTOR, "razon_social": "CLIENTE DEMO LTDA", "giro": "Comercio",
            "direccion": "Av Siempreviva 742", "comuna": "Santiago"}


def _dte(tipo=33, items=None, drs=None, **extra) -> DTEInput:
    items = items or [{"numero_linea": 1, "nombre": "Servicio", "cantidad": 1, "precio_unitario": 100000}]
    return DTEInput.model_validate({"tipo_dte": tipo, "emisor": EMISOR, "receptor": RECEPTOR, "items": items,
                                    "descuentos_recargos": drs, **extra})


# ---------------------------------------------------------------------------------------------
# Cálculo
# ---------------------------------------------------------------------------------------------
def test_factura_afecta_descuento_en_porcentaje_y_recargo_en_pesos():
    t = totales_de(_dte(drs=[DESC_10, REC_25000]))
    assert (t.subtotal, t.ajustes_dr, t.monto_neto, t.iva_monto, t.monto_total) == \
        (100000, [-10000, 25000], 115000, 21850, 136850)


def test_no_es_en_cascada():
    t = totales_de(_dte(drs=[DESC_10, DESC_10]))
    assert t.monto_neto == 80000          # 100.000 − 10.000 − 10.000, no 81.000


def test_redondeo_half_up():
    items = [{"numero_linea": 1, "nombre": "x", "cantidad": 1, "precio_unitario": 105}]
    t = totales_de(_dte(items=items, drs=[{"tipo": "D", "tipo_valor": "%", "valor": 10}]))
    assert t.ajustes_dr == [-11] and t.monto_neto == 94       # 10,5 → 11


def test_factura_exenta_descuenta_del_exento_sin_iva():
    t = totales_de(_dte(tipo=34, drs=[{"tipo": "D", "tipo_valor": "$", "valor": 5000}]))
    assert (t.grupo_dr, t.monto_neto, t.monto_exento, t.iva_monto, t.monto_total) == ("exento", 0, 95000, 0, 95000)


def test_sin_descuentos_nada_cambia():
    d = _dte()
    assert totales_de(d) == calcular_totales(d.items, d.tipo_dte)
    assert "descuentos_recargos" not in DTEInput.model_validate(
        {"tipo_dte": 33, "emisor": EMISOR, "receptor": RECEPTOR,
         "items": [{"numero_linea": 1, "nombre": "x", "precio_unitario": 1}]}).model_dump(exclude_unset=True)


@pytest.mark.parametrize("dr", [
    {"tipo": "D", "tipo_valor": "%", "valor": 101},
    {"tipo": "D", "tipo_valor": "%", "valor": 10.125},
    {"tipo": "D", "tipo_valor": "$", "valor": 100.5},
    {"tipo": "D", "tipo_valor": "$", "valor": 0},
    {"tipo": "X", "tipo_valor": "$", "valor": 1},
    {"tipo": "D", "tipo_valor": "M", "valor": 1},
    {"tipo": "D", "tipo_valor": "$", "valor": 1, "glosa": "g" * 46},
])
def test_formato_invalido(dr):
    with pytest.raises(ValidationError):
        _dte(drs=[dr])


def test_porcentaje_con_dos_decimales_es_valido():
    assert totales_de(_dte(drs=[{"tipo": "D", "tipo_valor": "%", "valor": 12.5}])).monto_neto == 87500


@pytest.mark.parametrize("caso", [
    {"tipo": 39},                                                                           # boleta
    {"tipo": 41},                                                                           # boleta exenta
    {"tipo": 33, "items": [{"numero_linea": 1, "nombre": "a", "precio_unitario": 100},
                           {"numero_linea": 2, "nombre": "b", "precio_unitario": 100, "exento": True}]},
    {"tipo": 61, "items": [{"numero_linea": 1, "nombre": "a", "precio_unitario": 100},
                           {"numero_linea": 2, "nombre": "b", "precio_unitario": 100, "exento": True}]},
    {"tipo": 33, "drs": [{"tipo": "D", "tipo_valor": "$", "valor": 100001}]},              # neto negativo
    {"tipo": 33, "drs": [{"tipo": "D", "tipo_valor": "%", "valor": 100}]},                 # neto cero
    {"tipo": 33, "drs": [DESC_10] * 21},                                                    # más de 20
])
def test_casos_fuera_de_la_spec_son_invalidos(caso):
    with pytest.raises(ValidationError):
        _dte(tipo=caso["tipo"], items=caso.get("items"), drs=caso.get("drs", [DESC_10]))


# ---------------------------------------------------------------------------------------------
# Emisión: XML contra el XSD por cada tipo
# ---------------------------------------------------------------------------------------------
@pytest.fixture
def con_cafs(instancia, admin):
    for tipo in (34, 52):
        with open(FIXTURES / f"caf_{tipo}.xml", "rb") as f:
            r = instancia.post("/api/v1/caf", headers=admin, files={"archivo": (f"caf_{tipo}.xml", f, "text/xml")})
        assert r.status_code in (200, 201), r.text
    return instancia


def _emitir(cliente, admin, cuerpo, **dte):
    r = cliente.post("/api/v1/dte/emitir", headers=admin, json={**cuerpo(**dte), "enviar": False})
    assert r.status_code == 200, r.text
    return r.json()


def _documento(respuesta) -> etree._Element:
    return etree.fromstring(base64.b64decode(respuesta["xml_envio_b64"])).find(".//s:Documento", NS)


def _dr_xml(doc) -> list[dict]:
    return [{h.tag.split("}")[1]: h.text for h in dr} for dr in doc.iterfind("s:DscRcgGlobal", NS)]


def _totales_xml(doc) -> dict:
    tot = doc.find("s:Encabezado/s:Totales", NS)
    return {h.tag.split("}")[1]: h.text for h in tot}


def test_factura_33_xml_y_totales(con_cafs, admin, cuerpo):
    j = _emitir(con_cafs, admin, cuerpo, items=ITEMS_100K, descuentos_recargos=[DESC_10, REC_25000])
    doc = _documento(j)
    assert _dr_xml(doc) == [
        {"NroLinDR": "1", "TpoMov": "D", "GlosaDR": "Descuento comercial", "TpoValor": "%", "ValorDR": "10"},
        {"NroLinDR": "2", "TpoMov": "R", "GlosaDR": "Recargo por urgencia", "TpoValor": "$", "ValorDR": "25000"},
    ]
    t = _totales_xml(doc)
    assert (t["MntNeto"], t["IVA"], t["MntTotal"]) == ("115000", "21850", "136850")
    assert j["monto_total"] == 136850
    hijos = [h.tag.split("}")[1] for h in doc]
    assert hijos.index("DscRcgGlobal") > max(i for i, h in enumerate(hijos) if h == "Detalle")
    ted_mnt = doc.find("s:TED/s:DD/s:MNT", NS)
    assert ted_mnt is not None and ted_mnt.text == "136850"


def test_factura_34_lleva_indexedr(con_cafs, admin, cuerpo):
    j = _emitir(con_cafs, admin, cuerpo, tipo=34, descuentos_recargos=[{"tipo": "D", "tipo_valor": "$", "valor": 1000}])
    doc = _documento(j)
    assert _dr_xml(doc)[0]["IndExeDR"] == "1"
    t = _totales_xml(doc)
    assert (t["MntExe"], t["MntTotal"]) == ("9000", "9000") and "IVA" not in t


@pytest.mark.parametrize("tipo", [52, 56, 61])
def test_guia_y_notas_validan_el_xsd(con_cafs, admin, cuerpo, tipo):
    extra = {}
    if tipo in (56, 61):
        f = _emitir(con_cafs, admin, cuerpo, descuentos_recargos=[DESC_10])
        extra["referencias"] = [{"numero_linea": 1, "tipo_doc_ref": 33, "folio_ref": f["folio"],
                                 "fecha_doc_ref": date.today().isoformat(), "razon_ref": "Anula"}]
    j = _emitir(con_cafs, admin, cuerpo, tipo=tipo, descuentos_recargos=[DESC_10], **extra)
    doc = _documento(j)
    assert _dr_xml(doc)[0]["TpoMov"] == "D" and "IndExeDR" not in _dr_xml(doc)[0]
    hijos = [h.tag.split("}")[1] for h in doc]
    if "Referencia" in hijos:
        assert hijos.index("DscRcgGlobal") < hijos.index("Referencia")


@pytest.mark.parametrize("drs", [[{"tipo": "D", "tipo_valor": "$", "valor": 20000}], [DESC_10] * 21])
def test_invalido_responde_422_sin_gastar_folio(instancia, admin, cuerpo, drs):
    antes = folio_siguiente()
    r = instancia.post("/api/v1/dte/emitir", headers=admin, json={**cuerpo(descuentos_recargos=drs), "enviar": False})
    assert r.status_code == 422, r.text
    assert r.json()["error"]["codigo"] == "validacion"
    assert folio_siguiente() == antes


def test_previsualizar_da_los_mismos_totales_que_emitir(instancia, admin, cuerpo, negocio):
    c = cuerpo(items=ITEMS_100K, descuentos_recargos=[DESC_10, REC_25000])
    p = instancia.post("/api/v1/dte/previsualizar", headers=admin, json={"dte": c["dte"]})
    assert p.status_code == 200, p.text
    assert p.json()["valido_xsd"], p.json().get("errores_xsd")
    j = _emitir(instancia, admin, cuerpo, items=ITEMS_100K, descuentos_recargos=[DESC_10, REC_25000])
    assert (p.json()["monto_neto"], p.json()["iva"], p.json()["monto_total"]) == (115000, 21850, j["monto_total"])


def test_xml_se_lee_de_vuelta_con_sus_totales(con_cafs, admin, cuerpo):
    from core.dte_xml import documento_desde_xml
    j = _emitir(con_cafs, admin, cuerpo, items=ITEMS_100K, descuentos_recargos=[DESC_10, REC_25000])
    leido = documento_desde_xml(base64.b64decode(j["xml_envio_b64"]))[0]
    assert [(d.tipo, d.tipo_valor, d.valor) for d in leido.descuentos_recargos] == [("D", "%", 10), ("R", "$", 25000)]
    assert totales_de(leido).monto_total == 136850
    pdf = con_cafs.post(f"/api/v1/dte/documentos/{j['dte_id']}/pdf", headers=admin)
    assert pdf.status_code == 200, pdf.text
