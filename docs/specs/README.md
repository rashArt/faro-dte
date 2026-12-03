# Specs de desarrollo

> **Estado (2026-12-02):** vigente. Reemplaza al plan por fases de despliegue
> ([`docs/deploy/PLAN.md`](../deploy/PLAN.md), fases 0 a 8 cerradas y desplegadas) como forma de
> planificar lo nuevo del fork (rama `servidor-produccion`).

Cada cambio se planifica en una **spec de su dominio**, se conversa antes de implementarse y se
cierra con su propio reporte. Ruta: `docs/specs/<dominio>/<NN>-<tema>.md`.

- `<dominio>` es la parte del motor que cambia: `envio`, `emision`, `pdf`…
- `<NN>` numera las specs del dominio en el orden en que nacen (`01`, `02`…).
- Cada spec trae: contexto, decisiones, fases con criterios de aceptación, pruebas y el avance.
- Una spec cerrada no se reescribe: si algo cambia, se corrige su encabezado (L11) o se abre otra.

Siguen vigentes [`CONSTITUCION.md`](../CONSTITUCION.md) y las
[convenciones del fork](../deploy/CONVENCIONES.md) (idioma, base de datos, migraciones, API).
Regla del fork: **solo el motor Python**; Go, Rust, las apps y el MCP no se tocan.

| Spec | Qué | Estado |
|---|---|---|
| [`envio/01-aviso-de-estado.md`](envio/01-aviso-de-estado.md) | Webhook con cada cambio de estado del documento y veredicto simulado en la demo | implementada |
| [`emision/01-referencias-oc-hes.md`](emision/01-referencias-oc-hes.md) | Referencias a documentos no tributarios (OC, HES, contrato…) | implementada |
| [`pdf/01-logo-emisor.md`](pdf/01-logo-emisor.md) | Logo de la empresa en el PDF | implementada |
| [`emision/02-descuento-recargo-global.md`](emision/02-descuento-recargo-global.md) | Descuento y recargo global (`DscRcgGlobal`) | implementada |
