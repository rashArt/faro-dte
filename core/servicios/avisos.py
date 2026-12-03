"""
core/servicios/avisos.py — Aviso de estado: Faro llama a la integración cuando cambia el estado de
un documento (spec docs/specs/envio/01-aviso-de-estado.md).

- **Un webhook por instancia** (tabla `webhooks`, `cuenta_id` nulo). Lo configura el
  administrador (`/api/v1/empresa/webhook`). El secreto de la firma va cifrado (L6) y nunca se
  devuelve, salvo una vez si lo generó Faro.
- **Se avisa el último estado, no la historia.** Cada cambio de estado del despacho
  (`core/servicios/envio.py`) llama a `marcar` dentro de su misma transacción: el documento queda
  con `aviso_estado='pendiente'` y el momento del cambio (`aviso_ocurrido_en`). Si cambia otra
  vez antes de entregarse, se avisa solo el nuevo.
- **Entrega al menos una vez**, en el mismo bucle del despacho (`entregar`): POST firmado con
  HMAC-SHA256, reintentos con espera creciente durante `AVISO_MAX_HORAS`; después `fallido`
  (aparece en `GET /dte/alertas`). Un 2xx es `entregado`.
- Cada documento pendiente lo toma un solo proceso (UPDATE condicional sobre `aviso_proximo`), y
  el resultado se guarda solo si el estado avisado sigue siendo el último: un cambio durante la
  entrega no se pierde.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from datetime import datetime, timedelta
from typing import Optional

import httpx

from core import datos, reloj
from core.config import settings
from core.errors import RecursoNoEncontrado, ValidacionError

log = logging.getLogger("dte.avisos")

PENDIENTE = "pendiente"
ENTREGADO = "entregado"
FALLIDO = "fallido"

EVENTO_ESTADO = "dte.estado"
EVENTO_PING = "ping"

# Espera antes de cada reintento, según cuántos fallaron (la última se repite).
_ESPERAS = (timedelta(seconds=30), timedelta(minutes=2), timedelta(minutes=10), timedelta(minutes=30),
            timedelta(hours=1), timedelta(hours=3), timedelta(hours=6))
# Cuánto dura la toma de un aviso por un proceso (más que una entrega lenta).
_TOMA = timedelta(minutes=2)
_TIMEOUT_SEG = 10
SECRETO_MINIMO = 32
SECRETO_MAXIMO = 200


# ---------------------------------------------------------------------------------------------
# Configuración (solo administrador)
# ---------------------------------------------------------------------------------------------
def ver() -> dict:
    """La configuración sin el secreto. 404 si no hay webhook."""
    fila = _fila()
    if fila is None:
        raise RecursoNoEncontrado("No hay webhook configurado.", codigo="sin_webhook")
    return _vista(fila)


def guardar(url: str, secreto: Optional[str], activo: bool = True) -> dict:
    """Crea o reemplaza el webhook de la instancia. Sin `secreto`: conserva el anterior o, la
    primera vez, genera uno y lo devuelve en esta respuesta (nunca más)."""
    url = _validar_url(url)
    generado = None
    if secreto is not None:
        secreto = secreto.strip()
        if not SECRETO_MINIMO <= len(secreto) <= SECRETO_MAXIMO:
            raise ValidacionError(f"El secreto debe tener entre {SECRETO_MINIMO} y {SECRETO_MAXIMO} caracteres.",
                                  codigo="secreto_invalido")
    ahora = _ahora()
    with datos.transaccion() as con:
        fila = con.execute("SELECT id FROM webhooks WHERE cuenta_id IS NULL").fetchone()
        if fila is None:
            if secreto is None:
                secreto = generado = secrets.token_urlsafe(32)
            con.execute("INSERT INTO webhooks (cuenta_id, url, secreto_cifrado, activo, creado_en, actualizado_en) "
                        "VALUES (NULL, ?, ?, ?, ?, ?)", (url, _cifrar(secreto), int(activo), ahora, ahora))
        elif secreto is None:
            con.execute("UPDATE webhooks SET url=?, activo=?, actualizado_en=? WHERE id=?",
                        (url, int(activo), ahora, fila["id"]))
        else:
            con.execute("UPDATE webhooks SET url=?, secreto_cifrado=?, activo=?, actualizado_en=? WHERE id=?",
                        (url, _cifrar(secreto), int(activo), ahora, fila["id"]))
    vista = ver()
    if generado:
        vista["secreto"] = generado
    return vista


def borrar() -> dict:
    """Deja de avisar: borra el webhook. Los avisos pendientes quedan sin entregar."""
    with datos.transaccion() as con:
        borrados = con.execute("DELETE FROM webhooks WHERE cuenta_id IS NULL").rowcount
    if not borrados:
        raise RecursoNoEncontrado("No hay webhook configurado.", codigo="sin_webhook")
    return {"borrado": True}


def probar() -> dict:
    """Manda un `ping` firmado al webhook y devuelve qué respondió."""
    fila = _fila()
    if fila is None:
        raise RecursoNoEncontrado("No hay webhook configurado.", codigo="sin_webhook")
    ahora = _ahora()
    cuerpo = {"event_id": f"ping-{secrets.token_hex(8)}", "ocurrido_en": ahora}
    ok, resultado = _post(fila, EVENTO_PING, cuerpo)
    _anotar_resultado(fila["id"], resultado, ahora)
    return {"entregado": ok, "resultado": resultado, "event_id": cuerpo["event_id"]}


# ---------------------------------------------------------------------------------------------
# Marca (la llama el despacho dentro de su transacción)
# ---------------------------------------------------------------------------------------------
def marcar(con, dte_id: int, ahora: str) -> None:
    """Deja pendiente el aviso del estado que el documento acaba de tomar. Sin webhook activo
    no marca nada: activarlo después no avisa la historia."""
    if con.execute("SELECT 1 FROM webhooks WHERE cuenta_id IS NULL AND activo=1").fetchone() is None:
        return
    con.execute("UPDATE dtes SET aviso_estado=?, aviso_ocurrido_en=?, aviso_intentos=0, aviso_proximo=?, "
                "aviso_motivo=NULL WHERE id=?", (PENDIENTE, ahora, ahora, dte_id))


# ---------------------------------------------------------------------------------------------
# Entrega (en el bucle del despacho)
# ---------------------------------------------------------------------------------------------
def entregar(limite: int = 20) -> int:
    """Una pasada: intenta entregar los avisos que tocan. Devuelve cuántos intentó."""
    fila_webhook = _fila(solo_activo=True)
    if fila_webhook is None:
        return 0
    ahora = _ahora()
    with datos.transaccion() as con:
        pendientes = con.execute(
            "SELECT id, aviso_ocurrido_en, aviso_proximo FROM dtes WHERE aviso_estado=? AND aviso_proximo<=? "
            "ORDER BY aviso_proximo LIMIT ?", (PENDIENTE, ahora, limite)).fetchall()
    intentos = 0
    for p in pendientes:
        if not _tomar(p["id"], p["aviso_ocurrido_en"], p["aviso_proximo"]):
            continue
        intentos += 1
        try:
            _entregar_uno(fila_webhook, p["id"])
        except Exception:  # noqa: BLE001 — un aviso no detiene el despacho
            log.exception("aviso: falló el documento %s", p["id"])
    return intentos


def _entregar_uno(fila_webhook, dte_id: int) -> None:
    doc = _documento(dte_id)
    if doc is None or doc["aviso_estado"] != PENDIENTE:
        return
    ocurrido = doc["aviso_ocurrido_en"]
    cuerpo = carga(doc)
    ok, resultado = _post(fila_webhook, EVENTO_ESTADO, cuerpo)
    ahora = _ahora()
    _anotar_resultado(fila_webhook["id"], resultado, ahora)
    with datos.transaccion() as con:
        if ok:
            con.execute("UPDATE dtes SET aviso_estado=?, aviso_proximo=NULL, aviso_motivo=NULL "
                        "WHERE id=? AND aviso_ocurrido_en=?", (ENTREGADO, dte_id, ocurrido))
            log.info("aviso entregado dte_id=%s estado=%s", dte_id, cuerpo["estado"])
            return
        intentos = doc["aviso_intentos"] + 1
        vencido = reloj.ahora() >= _fecha(ocurrido) + timedelta(hours=settings.aviso_max_horas)
        espera = _ESPERAS[min(intentos - 1, len(_ESPERAS) - 1)]
        con.execute("UPDATE dtes SET aviso_estado=?, aviso_intentos=?, aviso_proximo=?, aviso_motivo=? "
                    "WHERE id=? AND aviso_ocurrido_en=?",
                    (FALLIDO if vencido else PENDIENTE, intentos,
                     None if vencido else _iso(reloj.ahora() + espera), resultado[:500], dte_id, ocurrido))
    log.warning("aviso no entregado dte_id=%s intento=%s: %s%s", dte_id, intentos, resultado,
                " (se deja de intentar)" if vencido else "")


def carga(doc) -> dict:
    """El JSON del aviso: solo lo necesario para que la integración siga su flujo."""
    return {"event_id": event_id(doc["id"], doc["estado"], doc["aviso_ocurrido_en"]),
            "dte_id": doc["id"], "id_externo": _id_externo(doc["id"]),
            "tipo_dte": doc["tipo_dte"], "folio": doc["folio"], "ambiente": doc["ambiente"],
            "estado": doc["estado"], "motivo_sii": doc["motivo_sii"], "ocurrido_en": doc["aviso_ocurrido_en"]}


def event_id(dte_id: int, estado: str, ocurrido_en: str) -> str:
    return f"{dte_id}-{estado}-{re.sub(r'[^0-9]', '', ocurrido_en)[:20]}"


def firmar(secreto: str, t: int, cuerpo: bytes) -> str:
    """`X-Faro-Firma`: `t=<unix>,v1=<HMAC-SHA256(secreto, "<t>.<cuerpo>") en hex>`."""
    firma = hmac.new(secreto.encode("utf-8"), f"{t}.".encode("ascii") + cuerpo, hashlib.sha256).hexdigest()
    return f"t={t},v1={firma}"


# ---------------------------------------------------------------------------------------------
# Apoyo
# ---------------------------------------------------------------------------------------------
def _post(fila_webhook, evento: str, cuerpo: dict) -> tuple[bool, str]:
    datos_cuerpo = json.dumps(cuerpo, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    cabeceras = {"Content-Type": "application/json", "User-Agent": "Faro-Avisos/1",
                 "X-Faro-Evento": evento, "X-Faro-Evento-Id": cuerpo["event_id"],
                 "X-Faro-Firma": firmar(_descifrar(fila_webhook["secreto_cifrado"]), int(time.time()), datos_cuerpo)}
    try:
        r = httpx.post(fila_webhook["url"], content=datos_cuerpo, headers=cabeceras,
                       timeout=_TIMEOUT_SEG, follow_redirects=False)
    except Exception as e:  # noqa: BLE001 — red caída, DNS, timeout: se reintenta
        return False, f"{type(e).__name__}: {e}"[:500]
    return 200 <= r.status_code < 300, f"HTTP {r.status_code}"


def _validar_url(url: str) -> str:
    url = (url or "").strip()
    try:
        u = httpx.URL(url)
    except Exception:  # noqa: BLE001
        u = None
    if u is None or u.scheme not in ("http", "https") or not u.host:
        raise ValidacionError("La URL del webhook debe ser http o https, con dominio.", codigo="url_invalida")
    return url


def _fila(solo_activo: bool = False):
    sql = "SELECT * FROM webhooks WHERE cuenta_id IS NULL" + (" AND activo=1" if solo_activo else "")
    with datos.transaccion() as con:
        return con.execute(sql).fetchone()


def _vista(fila) -> dict:
    return {"url": fila["url"], "activo": bool(fila["activo"]), "tiene_secreto": bool(fila["secreto_cifrado"]),
            "ultimo_resultado": fila["ultimo_resultado"], "ultimo_intento_en": fila["ultimo_intento_en"],
            "creado_en": fila["creado_en"], "actualizado_en": fila["actualizado_en"]}


def _anotar_resultado(webhook_id: int, resultado: str, ahora: str) -> None:
    with datos.transaccion() as con:
        con.execute("UPDATE webhooks SET ultimo_resultado=?, ultimo_intento_en=? WHERE id=?",
                    (resultado[:500], ahora, webhook_id))


def _tomar(dte_id: int, ocurrido: str, proximo: str) -> bool:
    with datos.transaccion() as con:
        return con.execute(
            "UPDATE dtes SET aviso_proximo=? WHERE id=? AND aviso_estado=? AND aviso_ocurrido_en=? AND aviso_proximo=?",
            (_iso(reloj.ahora() + _TOMA), dte_id, PENDIENTE, ocurrido, proximo)).rowcount == 1


def _documento(dte_id: int):
    with datos.transaccion() as con:
        return con.execute("SELECT id, tipo_dte, folio, estado, ambiente, motivo_sii, aviso_estado, "
                           "aviso_ocurrido_en, aviso_intentos FROM dtes WHERE id=?", (dte_id,)).fetchone()


def _id_externo(dte_id: int) -> Optional[str]:
    with datos.transaccion() as con:
        fila = con.execute("SELECT id_externo FROM emisiones WHERE dte_id=? ORDER BY id DESC LIMIT 1",
                           (dte_id,)).fetchone()
    return fila["id_externo"] if fila else None


def _cifrar(secreto: str) -> bytes:
    from core.keystore import _fernet
    return _fernet().encrypt(secreto.encode("utf-8"))


def _descifrar(cifrado: bytes) -> str:
    from core.keystore import _fernet
    return _fernet().decrypt(bytes(cifrado)).decode("utf-8")


def _fecha(iso: str) -> datetime:
    return datetime.fromisoformat(iso)


def _ahora() -> str:
    return _iso(reloj.ahora())


def _iso(momento: datetime) -> str:
    return momento.isoformat(timespec="microseconds")
