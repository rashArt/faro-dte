# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

> ## 🛑 Antes de tocar nada: lee `docs/CONSTITUCION.md`
>
> Son **leyes inviolables**, cada una pagada con días de trabajo o con plata real del
> contribuyente. Es corto. La #1 en importancia: **la firma del DTE se hace solo con
> `core/sobre.py`** — firmar el DTE embebido en el sobre, o re-serializar después de firmar,
> hace que el SII lo rechace con `DTE-3-505`.
>
> **Descubrimiento progresivo** — carga solo lo que necesites:
>
> | archivo | cuándo |
> |---|---|
> | [`docs/CONSTITUCION.md`](docs/CONSTITUCION.md) | **siempre**, antes de escribir código |
> | [`docs/MAPA.md`](docs/MAPA.md) | para ubicar algo en el repo (índice → hojas) |
> | [`docs/LECCIONES-SII.md`](docs/LECCIONES-SII.md) | ante **cualquier error del SII** o si tocas firma/certificación |
>
> Agentes especializados en `.claude/agents/`: `dte-navegador` (buscar), `dte-code-writer`
> (implementar), `dte-code-reviewer`, `dte-doc-reviewer`, `dte-orquestador` (coordinar).
>
> **Lección más cara del proyecto**: la solución al `DTE-3-505` llevaba días escrita en un
> comentario de `certificacion_sii.py` mientras se probaban 11 variantes de firma contra el
> SII vivo. **Lee el repo antes de experimentar.**

> There is also an `AGENTS.md` with overlapping, more command-oriented notes. This file focuses on the "why" and the cross-file architecture. When they disagree, prefer what the code says.

## What this is

**Faro** (antes "DTE Chile"; repositorio `SebastianMoyano/faro-dte`, **beta**) es un proyecto para bajar las barreras de la
facturación electrónica en Chile: hecho por un emprendedor para emprendedores. Está **migrando de servidor a app de escritorio**
(la facilidad de uso manda) y el motor existe en Python (referencia), Go y Rust para correr en toda plataforma sin instalar nada.
Los principios P1 a P5 están al final de `docs/CONSTITUCION.md`; léelos junto con las leyes.

Chilean electronic-invoicing engine (**DTE** = Documento Tributario Electrónico) for the **SII** (Chile's tax authority). FastAPI REST API plus a set of standalone scripts used to drive SII **certification** (the SII's mandatory 16-case test suite that must pass before a company can emit real documents). Codebase, comments, and identifiers are in **Spanish** — match that when writing new code.

## Commands

```bash
# Always use the project venv (Python 3.14). Interpreter: .venv/bin/python
source .venv/bin/activate

python setup.py                              # create .env, SQLite DB, admin user
uvicorn main:app --reload --port 8000        # run API (docs at /docs, /redoc)
docker compose -f docker-compose.dev.yml up -d --build   # local dev (PostgreSQL); a client instance uses docker-compose.prod.yml, see docs/deploy/README.md

# pytest suite (fork, docs/deploy/PLAN.md): temp DB, fictitious CAF/cert, open findings as strict xfail
.venv/bin/python -m pytest
# Historical tests are plain scripts in tests/scripts/ (not pytest) — run them from the repo root:
.venv/bin/python tests/scripts/test_mvp.py                 # core modules smoke test (no server)
.venv/bin/python tests/scripts/test_orchestrator.py        # end-to-end orchestrator integration test

# Certification workflow (see docs/CERTIFICACION.md):
.venv/bin/python dry_run_certificacion.py    # generate+validate 16 cases locally, NO network
.venv/bin/python certificacion_sii.py        # generate + SOAP-send 16 cases to SII (needs cert password)
./ejecutar_certificacion.sh                  # wrapper: prompts cert password, then runs the above
.venv/bin/python solicitar_caf_sii.py --tipo 61 --cantidad 100   # request CAF folios from SII
.venv/bin/python load_cafs.py                # load CAF XML files into the DB
```

Admin user created on first boot with a **random password** printed once to the log (or `ADMIN_PASSWORD` if set).

## Architecture

Request/CLI flow: **assign folio → build TED (stamp) → generate DTE XML → sign → package into EnvioDTE → send to SII → persist**. `core/orchestrator.py::OrquestadorDTE.emitir_dte` is the canonical implementation of this whole pipeline and the best single file to read first — the certification scripts reimplement the same steps inline. In the fork (`servidor-produccion`), `POST /api/v1/dte/emitir` goes through `core/servicios/emision.py` instead: it prevalidates without a folio, reserves `id_externo` + folio + `dtes` row in one transaction and reuses the orchestrators' steps (`_timbrar`, `generar_documento`, `generar_pdf`); see `docs/deploy/PLAN.md` phase 2. Sending is separate (phase 5): with `enviar` (default) `core/servicios/envio.py` sends the **stored** envelope verbatim in the background and records the SII verdict per document (`GET /api/v1/dte/{id}/estado`); `ENVIO_SII=desactivado` (default) keeps everything off the SII. The deploy plan (`docs/deploy/PLAN.md`) is closed: new fork work is planned as **specs per domain** in `docs/specs/<dominio>/<NN>-<tema>.md` (index `docs/specs/README.md`), e.g. the status webhook + simulated verdict in demo (`core/servicios/avisos.py`), OC/HES references (`core/referencias.py`) and the company logo in the PDF (`core/logo.py`).

**El paso de firma+empaquetado es el más delicado de todo el motor y vive en `core/sobre.py`.**
El SII verifica la firma del DTE extrayéndolo como documento independiente, así que el DTE se
firma *standalone* y el sobre se arma **concatenando strings** con el DTE insertado verbatim —
nunca se re-serializa lo firmado. Verificado contra el SII (TrackID 253113966 → `ACEPTADOS: 1`).
Ver [`docs/LECCIONES-SII.md`](docs/LECCIONES-SII.md).

**`core/` — business logic (no FastAPI imports):**
- `orchestrator.py` — orchestrates the full emission pipeline (folio → TED → XML → sign → PDF → EnvioDTE → DB).
- `dte.py` — Pydantic models (`DTEInput`, `EmisorModel`, `ReceptorModel`, `ItemDTE`), `GeneradorDTE` (builds the DTE + `EnvioDTE` XML), `calcular_totales`, and the `TipoDTE` enum (33/34/39/41/52/56/61). **Element order in the XML is XSD-significant** — the SII rejects out-of-order tags; changes here are validated against `core/xsd/`.
- `caf.py` — `ManejadorCAF` parses the SII's CAF folio-authorization file and generates the **TED** (the PDF417 stamp). Critically: the TED is signed with **the CAF's own private key**, NOT the taxpayer's certificate.
- `crypto.py` — `CertificadoDigital` (loads `.p12`/`.pfx` in memory) and `firmar_documento_xml` (XMLDSig). Must be **RSA-SHA1 + C14N** for SII compatibility, not SHA-256.
- `sii.py` — `ClienteSII` SOAP client. Auth is seed→sign→token (`obtener_semilla`/`obtener_token`, token ~1h). `AmbienteSII` selects Maullín (certificación) vs Palena (producción) URLs.
- `database.py` / `models.py` — DB facade + CRUD (queries still written with `?`). Since the fork's phase 1 it runs on SQLAlchemy Core (`core/datos.py`) over SQLite or PostgreSQL (`DATABASE_URL`), and the schema belongs to **Alembic** (`migraciones/`, `core/migrar.py`): the legacy `CREATE TABLE IF NOT EXISTS`/`ALTER` in modules is ignored, and `tests/unit/test_esquema.py` fails if it drifts from the migrations. Tables in `docs/deploy/schema.dbml`. Folio consumption (`consumir_siguiente_folio`) is **atomic** (`BEGIN IMMEDIATE` in SQLite, `SELECT … FOR UPDATE` in PostgreSQL) to avoid a TOCTOU race — preserve that when touching folio logic.
- `pdf_gen.py` — ReportLab PDF with the PDF417 TED stamp; `NOMBRES_DTE` maps type→label.
- `rut.py` — Chilean RUT validator (módulo 11). `auth.py` — JWT; passwords use `sha256_crypt` (deliberately not bcrypt — a passlib/bcrypt version incompatibility).

**`api/routes/` — FastAPI routers**, one per domain (`apikeys`, `auditoria`, `auth`, `caf`, `certificado`, `consulta`, `db`, `dte`, `keystore`, `mipyme`, `monitoreo`, `onboarding`, `simulacion`, `status`, `valores` — 15 total), all mounted under `/api/v1` in `main.py`. `certificado`, `caf`, `dte` y `status` están protegidos a nivel de router (`dependencies=[Depends(requerir_autenticacion)]` en `main.py`); `requerir_autenticacion` (`core/auth.py`) acepta **JWT o API key** (`core/apikeys.py`, UI en `/apikeys`). En el fork (fase 4) hay dos roles: los usuarios con login son `administrador`; una API key es un token `integracion` y lo que puede está en una sola lista (`core/autorizacion.py`, el resto 403). `db/*` es alias obsoleto (solo administrador) de `/dte/documentos`, `/caf` y `/auditoria`; las peticiones que cambian algo quedan en `audit_log` con su actor (`api/auditoria.py`).

**`core/config.py`** — single `settings` singleton (pydantic-settings, reads `.env`). Import it, don't read env vars directly.

**El motor también existe en Rust** (`nucleo-rs/`, fase 8 de `docs/PLAN-PORT.md`, 2026-10-12): mismos gates que Go
(corpus dorado 15/15, esquema dorado 23/23, contrato dorado Python vs Rust 203/203, MCP con 20 tools), ver
`nucleo-rs/README.md`. **Rust es el destino final del port.** La app de escritorio se llama **Faro** desde 2026-10-12 (antes "DTE Chile";
carpeta de datos `Faro`, la antigua se renombra sola; nombres internos sin cambio: paquete `dtechile`, binarios `nucleo-*`, conector MCP `dte-chile`).
Hay dos apps con **la misma interfaz** (`app/frontend/dist`): **Faro en Tauri (`app-rs/`, motor Rust adentro) es la que se publica**;
la Wails (`app/`, motor Go adentro; define los mismos 18 bindings desde Go, mientras que en Tauri los define `tauri.js`) es la construcción alternativa mientras dura la transición.
Dirección: de servidor + panel web a app fácil de usar; la versión web (`/app`, servida por cualquiera de los motores) queda para la sala de clases.

**El motor también existe en Go** (`nucleo/`, fase 7 de `docs/PLAN-PORT.md`, cerrada 2026-10-11): `nucleo/servidor` atiende
todas las rutas de la API Python con el mismo contrato que FastAPI (`tools/contrato_api.py` lo exige idéntico) más las
propias de Go (boletas REST, RVD, MCP), y la app de escritorio (`app/`) lo corre en su propio proceso, sin Python.
Lo que quedó distinto a propósito (PDF no byte a byte, sin Swagger) está decidido en `docs/COMPARACION-PYTHON-GO.md`. Python sigue siendo la referencia que fija el
comportamiento (corpus dorado, contrato dorado); cualquier cambio en una ruta se hace en los tres motores (Python, Go, Rust) y se mide.

## Conventions & gotchas

- **XML for the SII is `ISO-8859-1`, not UTF-8**, and sent without pretty-printing. The DB stores the signed XML decoded as ISO-8859-1.
- **`EPR` NO significa "aceptado"** — significa "Envío Procesado" (el *sobre* se procesó). El veredicto está en `ACEPTADOS`/`RECHAZADOS`. Este malentendido tuvo al proyecto creyendo que el pipeline funcionaba mientras el SII rechazaba todo.
- **En el motor Python el ambiente es de la empresa, no del `.env`** (fork, fase 7 de `docs/deploy/PLAN.md`, 2026-11-14): léelo con `core.ambiente.ambiente_actual()`, nunca con `settings.sii_ambiente` (solo el valor inicial). Se cambia por `PUT /api/v1/empresa/ambiente`. Cada CAF, documento, emisión y RVD guarda su `ambiente` (llave foránea a `ambientes`, migración `0005`): toda consulta por folio, CAF o `id_externo` filtra por ambiente, y resuélvelo **antes** de abrir una transacción (leerlo usa otra conexión). Una instancia atiende a una sola empresa (`/api/v1/empresa`, `core/empresa.py`). Un CAF vencido (6 meses) no se usa: el CAF lo elige `core/models.py::_elegir_caf`. Una empresa puede estar en `simulacion` (modo demo, el valor por defecto del compose): se crea sin validar el RUT y nunca toca al SII; antes de hablarle al SII pregunta `core.ambiente.usa_sii(ambiente)`. El RUT se valida al pasar a certificación.
- **La resolución del SII depende del ambiente y de la empresa** (L4): para la carátula usa `core.resolucion.resolucion_emisor(rut)`; `settings.resolucion` es solo el valor por defecto del ambiente. Nunca `sii_fecha_resolucion`/`sii_numero_resolucion` a pelo (son los de producción → `CRT-3-19` en certificación).
- **La bóveda con PIN existe solo en el motor Rust** (`nucleo-rs/src/servidor/boveda.rs`, 2026-10-13): con `boveda.json` en la carpeta de datos el motor arranca bloqueado y `cifrar`/`descifrar` fallan con `MENSAJE_BLOQUEADA` → 423 `boveda_bloqueada`. `Servidor::cifrar` devuelve `Result`; no asumas un Fernet siempre disponible. Python y Go no la tienen a propósito (es de la app de escritorio); la interfaz lo detecta por el 404 de `GET /api/v1/boveda`.
- **Los datos del emisor (razón social, giro, código de actividad, dirección) son por negocio** (tabla `negocios`, `PUT /api/v1/keystore/negocios/{id}`, pantalla "Mi empresa" de la app, 2026-10-13). `EMPRESA_*` del `.env` / `settings.empresa_*` es solo el valor heredado para instalaciones viejas; no agregues lógica nueva que dependa de él.
- `.p12`/`.pfx` certificates are **never stored in plaintext**: they are signed with in memory, and persisted only **encrypted** (Fernet with `DTE_MASTER_KEY`, `.p12` and password) in the keystore (`core/keystore.py`, L6). Never write them in clear to disk, the DB, logs or a public path. A local `firma.pfx` (path configurable via `DTE_CERT_PATH`) is used as a dev fallback.
- Certification status: the boleta certification (39/41) is **complete** (2026-07-22, `docs/CERTIFICACION.md`); facturas in certification are accepted but the full 16-case set still depends on T33/T61 folios the SII rate-limits (`docs/LECCIONES-SII.md`). Read those two docs before working on certification; the old `task.md` is a local, git-ignored history file.
- Generated artifacts live under `storage/` (`dtes/`, `pdfs/`, `cafs/`, and `dtes_cert/`/`pdfs_cert/` for certification runs); results summaries are `storage/resultados_*.json`.
- Adding a new DTE type: extend `TipoDTE` in `core/dte.py`, add to `NOMBRES_DTE` in `core/pdf_gen.py`, and handle exempt-IVA logic in `calcular_totales`.
