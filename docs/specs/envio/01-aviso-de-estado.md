# Envío 01 — Aviso de estado (webhook) y veredicto simulado

> **Estado (2026-12-02): implementada.** Migración `0006`, `core/servicios/avisos.py`,
> rutas `/api/v1/empresa/webhook`, flujo `http/flujos/05-aviso-de-estado.http`, pruebas
> `tests/api/test_avisos.py` (SQLite). **Pendiente:** la suite en PostgreSQL (la migración `0006`
> no se corrió contra Postgres en esta entrega) y probar el flujo contra la demo desplegada.

## Contexto

Al emitir con `enviar` (por defecto), el despacho (`core/servicios/envio.py`) corre cada 15 s
dentro de Faro: envía el sobre guardado y consulta el veredicto al SII con esperas crecientes.
Cada paso actualiza `dtes.estado`:

```
generado ─► enviado ─► aceptado | aceptado_con_reparos | rechazado
   │           └─ sin veredicto tras VEREDICTO_ALERTA_HORAS ─► sin_veredicto
   └─ ENVIO_MAX_INTENTOS fallos ─► envio_fallido
```

Hasta ahora una integración solo se enteraba preguntando (`GET /dte/{id}/estado`), sin saber
cuándo cambia. Esta spec invierte la dirección: **cuando el estado cambia, Faro llama a la
integración.** La consulta directa sigue disponible.

En la demo (`simulacion`) el documento nunca salía al SII y se quedaba en `generado`, así que una
integración no podía probar su flujo completo. Esta spec agrega un veredicto simulado.

El `NOTIF_WEBHOOK_URL` que ya existe (`core/folios_auto.py`) es otra cosa: avisa eventos de
folios, se configura en el `.env`, no firma ni reintenta. No se toca.

## Decisiones

| # | Decisión |
|---|---|
| D1 | **Un webhook por instancia** (una instancia = una empresa). La tabla `webhooks` lleva `cuenta_id` nulo para poder tener, más adelante, uno por token sin migrar datos. |
| D2 | **Se avisan todos los cambios de estado** que hace el despacho, para servir a cualquier integración y no solo a SIPSO. |
| D3 | **Se avisa el último estado, no la historia.** Si hubo dos cambios mientras la integración estaba caída, llega el último. Sin tabla de eventos ni servicio aparte: cinco columnas `aviso_*` en `dtes` y la entrega corre en el mismo bucle del despacho. |
| D4 | **Entrega al menos una vez.** Reintentos con espera creciente (30 s, 2 min, 10 min, 30 min, 1 h, 3 h y luego cada 6 h) durante `AVISO_MAX_HORAS` (48 por defecto); después queda `fallido` y aparece en `GET /dte/alertas`. Un 2xx es entregado. |
| D5 | **Firma HMAC-SHA256** con el secreto del webhook sobre `"<t>.<cuerpo>"`, en la cabecera `X-Faro-Firma: t=<unix>,v1=<hex>`. La integración verifica la firma, rechaza un `t` viejo (5 min) y descarta un `event_id` repetido. |
| D6 | **El secreto lo puede dar la integración** (SIPSO lo genera y lo guarda de su lado) o lo genera Faro si no viene; en ese caso se devuelve **una sola vez**. Se guarda cifrado con Fernet (`DTE_MASTER_KEY`, L6). `GET` nunca lo devuelve. |
| D7 | **JSON mínimo**, solo lo necesario para continuar el flujo de la integración. |
| D8 | **Veredicto simulado automático en `simulacion`**: el despacho recorre los mismos pasos que en certificación y producción, sin hablar con el SII: `generado` → `enviado` → `aceptado`. Así el aviso sale igual. El camino de rechazo no se simula: se prueba en certificación o con pruebas. |
| D9 | **El despacho arranca siempre.** Con `ENVIO_SII=desactivado` no envía ni consulta documentos reales, pero simula los de la demo y entrega los avisos. |
| D10 | `POST /dte/{id}/enviar` en `simulacion` sigue respondiendo 409 `ambiente_sin_sii`: el veredicto simulado corre solo para lo emitido con `enviar`. |

## El aviso

```
POST <url del webhook>
Content-Type: application/json
X-Faro-Evento: dte.estado          (o "ping" en la prueba)
X-Faro-Evento-Id: <event_id>
X-Faro-Firma: t=1764689400,v1=<HMAC-SHA256(secreto, "1764689400.<cuerpo>") en hex>

{"event_id": "123-rechazado-20261202153000123456", "dte_id": 123, "id_externo": "PF-881",
 "tipo_dte": 33, "folio": 45, "ambiente": "produccion", "estado": "rechazado",
 "motivo_sii": "…", "ocurrido_en": "2026-12-02T15:30:00.123456-03:00"}
```

- `event_id` = `<dte_id>-<estado>-<momento del cambio>`: un reintento repite el mismo.
- `id_externo` es el de la emisión (nulo si el documento no nació por `POST /dte/emitir`).
- La entrega no garantiza orden: con `ocurrido_en` la integración ignora un aviso más viejo que
  el estado que ya tiene.
- Responder 2xx de inmediato y procesar después. Un 3xx, 4xx o 5xx, o más de 10 s, se reintenta.

Verificación en la integración (pseudocódigo):

```
t, v1 = parsear(X-Faro-Firma)
esperado = hex(hmac_sha256(secreto, t + "." + cuerpo_crudo))
aceptar si comparar_constante(v1, esperado) y |ahora - t| <= 300 y event_id no procesado
```

## Configuración (solo administrador)

```
PUT    /api/v1/empresa/webhook          {"url": "https://…", "secreto": "…(opcional, 32+)", "activo": true}
GET    /api/v1/empresa/webhook          → url, activo, tiene_secreto, último resultado (nunca el secreto)
DELETE /api/v1/empresa/webhook          → deja de avisar (borra la configuración)
POST   /api/v1/empresa/webhook/prueba   → manda un "ping" firmado y devuelve el resultado
```

- `url`: solo `http` o `https`. 422 si no.
- `secreto`: opcional, 32 a 200 caracteres. Sin él, la primera vez Faro genera uno y lo devuelve
  en esa respuesta (`secreto`), nunca más. Un `PUT` sin `secreto` sobre un webhook existente
  conserva el anterior.
- Un token de integración recibe 403 (lo configura el administrador, D-27 de SIPSO).

## Fases

### F1 — Veredicto simulado ✅
- `programar` en `simulacion` deja el documento con `seguimiento=1` (sigue respondiendo
  `"envio": "simulacion"`).
- El ciclo simula: `generado` → `enviado` (sin TrackID) y, a los 20 s, `aceptado`, con
  `motivo_sii` que dice que fue simulado.
- El despacho arranca siempre (D9); los documentos reales siguen exigiendo `ENVIO_SII=activo`.
- **Aceptación:** en demo, una factura emitida con `enviar` llega a `aceptado` sin tocar al SII.

### F2 — Webhook ✅
- Migración `0006`: tabla `webhooks` y columnas `aviso_estado`, `aviso_ocurrido_en`,
  `aviso_intentos`, `aviso_proximo`, `aviso_motivo` en `dtes`.
- `core/servicios/avisos.py`: configuración, marca del aviso en el mismo `UPDATE` del cambio de
  estado, entrega firmada con reintentos y prueba.
- `GET /dte/alertas` suma `avisos_fallidos`; `GET /dte/{id}/estado` suma `aviso_estado`.
- **Aceptación:** con el webhook configurado, cada cambio de estado llega firmado; si la
  integración falla se reintenta; un aviso entregado no se repite; un cambio durante una entrega
  no se pierde.

### F3 — Documentación y flujo `.http` ✅
- `http/flujos/05-aviso-de-estado.http`, [`INTEGRACION.md`](../../deploy/INTEGRACION.md) y
  `.env` de ejemplo (`AVISO_MAX_HORAS`).

## Pruebas

`tests/api/test_avisos.py`: configuración y 403 al token, secreto generado una sola vez, firma
verificable, reintento con espera, entregado no se repite, cambio durante la entrega,
`fallido` al vencer el plazo, veredicto simulado en demo con aviso, despacho desactivado que no
toca documentos reales.

## Avance
- 2026-12-02 — Spec acordada e implementada (F1–F3).
