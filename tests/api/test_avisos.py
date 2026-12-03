"""
Aviso de estado por webhook y veredicto simulado (docs/specs/envio/01-aviso-de-estado.md). El
receptor del webhook y el SII son falsos: la suite nunca sale a la red.

- Solo el administrador configura el webhook; el secreto se guarda cifrado y, si lo genera Faro,
  se devuelve una sola vez.
- Cada cambio de estado del despacho deja un aviso pendiente; la entrega va firmada (HMAC) y se
  reintenta con espera; entregado no se repite; un cambio durante la entrega no se pierde; al
  vencer el plazo queda `fallido` y aparece en las alertas.
- En la demo (`simulacion`) el despacho simula `enviado` → `aceptado` sin tocar al SII, aunque
  `ENVIO_SII` esté desactivado, y los documentos reales no se tocan.
"""
from __future__ import annotations

import hashlib
import hmac
import json

import pytest

from tests.api.test_ambientes import DATOS, _cargar_caf, demo, sii_prohibido, sin_empresa  # noqa: F401
from tests.api.test_envio import _emitir, _estado, _mas_tarde, activo, negocio, reloj_libre, sii  # noqa: F401
from tests.conftest import RUT_EMISOR

URL = "https://integracion.ejemplo.cl/api/dte/webhook/abc"
SECRETO = "s" * 40


@pytest.fixture
def receptor(monkeypatch):
    """Receptor falso del webhook: guarda cada POST y responde `estado` (o lanza `falla`)."""
    from core.servicios import avisos

    class Receptor:
        recibidos: list = []
        estado = 200
        falla = None
        durante = None   # función que corre en medio de la entrega (simula un cambio concurrente)

        @property
        def cuerpos(self):
            return [json.loads(r["contenido"]) for r in self.recibidos]

    rec = Receptor()
    rec.recibidos = []

    class Respuesta:
        def __init__(self, codigo):
            self.status_code = codigo

    def post(url, content, headers, timeout, follow_redirects):
        if rec.durante:
            rec.durante()
            rec.durante = None
        if rec.falla:
            raise rec.falla
        rec.recibidos.append({"url": url, "contenido": content, "cabeceras": headers})
        return Respuesta(rec.estado)

    monkeypatch.setattr(avisos.httpx, "post", post)
    return rec


@pytest.fixture
def sin_webhook():
    from core.database import get_db
    with get_db() as con:
        con.execute("DELETE FROM webhooks")
    yield
    with get_db() as con:
        con.execute("DELETE FROM webhooks")


@pytest.fixture
def webhook(instancia, admin, sin_webhook):
    r = instancia.put("/api/v1/empresa/webhook", headers=admin, json={"url": URL, "secreto": SECRETO})
    assert r.status_code == 200, r.text
    return r.json()


def _verificar(recibido, secreto=SECRETO) -> dict:
    """Lo que hace la integración: comprobar la firma sobre el cuerpo crudo."""
    t, v1 = (p.split("=", 1)[1] for p in recibido["cabeceras"]["X-Faro-Firma"].split(","))
    esperado = hmac.new(secreto.encode(), f"{t}.".encode() + recibido["contenido"], hashlib.sha256).hexdigest()
    assert hmac.compare_digest(v1, esperado)
    return json.loads(recibido["contenido"])


# ---------------------------------------------------------------------------------------------
# Configuración
# ---------------------------------------------------------------------------------------------
def test_solo_el_administrador_configura_el_webhook(instancia, admin, sin_webhook):
    from tests.api.test_autorizacion import _token
    cab = _token(instancia, admin, "avisos")[0]
    for metodo, ruta in (("GET", "/api/v1/empresa/webhook"), ("PUT", "/api/v1/empresa/webhook"),
                         ("DELETE", "/api/v1/empresa/webhook"), ("POST", "/api/v1/empresa/webhook/prueba")):
        r = instancia.request(metodo, ruta, headers=cab, json={"url": URL})
        assert r.status_code == 403, (metodo, ruta, r.text)


def test_secreto_generado_se_ve_una_sola_vez(instancia, admin, sin_webhook):
    assert instancia.get("/api/v1/empresa/webhook", headers=admin).status_code == 404
    r = instancia.put("/api/v1/empresa/webhook", headers=admin, json={"url": URL})
    assert r.status_code == 200, r.text
    assert len(r.json()["secreto"]) >= 32
    vista = instancia.get("/api/v1/empresa/webhook", headers=admin).json()
    assert vista["url"] == URL and vista["tiene_secreto"] and "secreto" not in vista
    r = instancia.put("/api/v1/empresa/webhook", headers=admin, json={"url": URL + "2"})
    assert "secreto" not in r.json() and r.json()["url"] == URL + "2"     # conserva el secreto
    from core.database import obtenerUno
    cifrado = obtenerUno("SELECT secreto_cifrado FROM webhooks")[0]
    assert b"s" * 40 not in bytes(cifrado)


@pytest.mark.parametrize("cuerpo", [{"url": "ftp://x.cl/a"}, {"url": "no es url"}, {"url": URL, "secreto": "corto"}])
def test_webhook_invalido_responde_422(instancia, admin, sin_webhook, cuerpo):
    r = instancia.put("/api/v1/empresa/webhook", headers=admin, json=cuerpo)
    assert r.status_code == 422, r.text


def test_prueba_manda_un_ping_firmado(instancia, admin, webhook, receptor):
    r = instancia.post("/api/v1/empresa/webhook/prueba", headers=admin)
    assert r.status_code == 200 and r.json()["entregado"], r.text
    assert receptor.recibidos[0]["cabeceras"]["X-Faro-Evento"] == "ping"
    _verificar(receptor.recibidos[0])
    assert instancia.get("/api/v1/empresa/webhook", headers=admin).json()["ultimo_resultado"] == "HTTP 200"
    assert instancia.delete("/api/v1/empresa/webhook", headers=admin).json() == {"borrado": True}
    assert instancia.post("/api/v1/empresa/webhook/prueba", headers=admin).status_code == 404


# ---------------------------------------------------------------------------------------------
# Entrega
# ---------------------------------------------------------------------------------------------
def test_cada_cambio_de_estado_llega_firmado(instancia, admin, cuerpo, negocio, activo, sii, reloj_libre,
                                             webhook, receptor):
    from core.servicios import avisos, envio
    j = _emitir(instancia, admin, cuerpo(), id_externo="PF-881")
    envio.ciclo()
    assert avisos.entregar() == 1
    _mas_tarde(reloj_libre, minutes=1)
    envio.ciclo()
    assert avisos.entregar() == 1
    estados = [_verificar(r)["estado"] for r in receptor.recibidos]
    assert estados == ["enviado", "aceptado"]
    ultimo = receptor.cuerpos[-1]
    assert set(ultimo) == {"event_id", "dte_id", "id_externo", "tipo_dte", "folio", "ambiente", "estado",
                           "motivo_sii", "ocurrido_en"}
    assert (ultimo["dte_id"], ultimo["id_externo"], ultimo["tipo_dte"], ultimo["ambiente"]) == \
        (j["dte_id"], "PF-881", 33, "certificacion")
    assert receptor.recibidos[-1]["cabeceras"]["X-Faro-Evento-Id"] == ultimo["event_id"]
    assert avisos.entregar() == 0                                      # entregado no se repite
    assert _estado(instancia, admin, j["dte_id"])["aviso_estado"] == "entregado"


def test_sin_webhook_no_se_marca_nada(instancia, admin, cuerpo, negocio, activo, sii, sin_webhook, receptor):
    from core.servicios import avisos, envio
    j = _emitir(instancia, admin, cuerpo())
    envio.ciclo()
    assert avisos.entregar() == 0 and receptor.recibidos == []
    assert _estado(instancia, admin, j["dte_id"])["aviso_estado"] is None


def test_falla_se_reintenta_con_espera(instancia, admin, cuerpo, negocio, activo, sii, reloj_libre,
                                       webhook, receptor):
    from core.servicios import avisos, envio
    j = _emitir(instancia, admin, cuerpo())
    envio.ciclo()
    receptor.estado = 503
    assert avisos.entregar() == 1
    assert avisos.entregar() == 0                                      # espera antes de reintentar
    _mas_tarde(reloj_libre, seconds=40)
    receptor.estado = 200
    assert avisos.entregar() == 1
    assert len(receptor.recibidos) == 2
    assert receptor.cuerpos[0]["event_id"] == receptor.cuerpos[1]["event_id"]   # el mismo aviso
    assert _estado(instancia, admin, j["dte_id"])["aviso_estado"] == "entregado"


def test_cambio_durante_la_entrega_no_se_pierde(instancia, admin, cuerpo, negocio, activo, sii, reloj_libre,
                                                webhook, receptor):
    from core.servicios import avisos, envio
    j = _emitir(instancia, admin, cuerpo())
    envio.ciclo()

    def llega_el_veredicto():
        _mas_tarde(reloj_libre, minutes=1)
        envio.ciclo()
    receptor.durante = llega_el_veredicto
    assert avisos.entregar() == 1                     # entregó "enviado" mientras pasaba a "aceptado"
    assert _estado(instancia, admin, j["dte_id"])["aviso_estado"] == "pendiente"
    assert avisos.entregar() == 1
    assert [c["estado"] for c in receptor.cuerpos] == ["enviado", "aceptado"]


def test_al_vencer_el_plazo_queda_fallido_en_alertas(instancia, admin, cuerpo, negocio, activo, sii, reloj_libre,
                                                     webhook, receptor):
    from core.servicios import avisos, envio
    j = _emitir(instancia, admin, cuerpo())
    envio.ciclo()
    receptor.falla = ConnectionError("sin red")
    avisos.entregar()
    _mas_tarde(reloj_libre, hours=49)
    avisos.entregar()
    assert _estado(instancia, admin, j["dte_id"])["aviso_estado"] == "fallido"
    alertas = instancia.get("/api/v1/dte/alertas", headers=admin).json()
    assert [a["dte_id"] for a in alertas["avisos_fallidos"]] == [j["dte_id"]]
    assert "ConnectionError" in alertas["avisos_fallidos"][0]["aviso_motivo"]


# ---------------------------------------------------------------------------------------------
# Demo: veredicto simulado
# ---------------------------------------------------------------------------------------------
def test_en_demo_el_veredicto_es_simulado_y_se_avisa(demo, admin, cuerpo, reloj_libre, receptor, sin_webhook):
    from core.servicios import avisos, envio
    r = demo.put("/api/v1/empresa/webhook", headers=admin, json={"url": URL, "secreto": SECRETO})
    assert r.status_code == 200, r.text
    assert _cargar_caf(demo, admin).status_code in (200, 201)
    c = cuerpo()
    del c["dte"]["emisor"], c["certificado_p12_b64"], c["password_certificado"]
    j = _emitir(demo, admin, c, id_externo="demo-1")
    assert (j["envio"], j["estado"]) == ("simulacion", "generado")
    assert envio.ciclo() == {"envios": 0, "consultas": 0}             # ENVIO_SII desactivado: nada real
    assert envio.simular() == 1
    assert _estado(demo, admin, j["dte_id"])["estado"] == "enviado"
    assert envio.simular() == 0                                        # el veredicto tarda unos segundos
    _mas_tarde(reloj_libre, seconds=30)
    assert envio.simular() == 1
    e = _estado(demo, admin, j["dte_id"])
    assert e["estado"] == "aceptado" and e["track_id"] is None and "Simulación" in e["motivo_sii"]
    assert avisos.entregar() == 1
    ultimo = _verificar(receptor.recibidos[-1])
    assert (ultimo["estado"], ultimo["ambiente"], ultimo["id_externo"]) == ("aceptado", "simulacion", "demo-1")


def test_despacho_desactivado_no_toca_documentos_reales(instancia, admin, cuerpo, negocio, sii):
    from core.servicios import envio
    j = _emitir(instancia, admin, cuerpo(), enviar=True)
    assert j["envio"] == "desactivado"
    assert envio.pasada() == {"envios": 0, "consultas": 0, "simulados": 0, "avisos": 0}
    assert sii.envios == [] and _estado(instancia, admin, j["dte_id"])["estado"] == "generado"
