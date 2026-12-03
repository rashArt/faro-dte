# Emisión 02 — Descuento y recargo global (`DscRcgGlobal`)

> **Estado (2026-12-03): implementada (F1–F4).** `DescuentoRecargoModel`, `totales_de` y
> `_agregar_descuento_recargo` en `core/dte.py`, PDF, lectura de vuelta, pruebas
> `tests/api/test_descuento_recargo.py`, flujo `http/flujos/07-descuento-recargo.http`.
> **No verificado contra el SII** (F5). Pedido de SIPSO: `apidte-descuento-recargo-global.md`
> (#541, D-17).

## Contexto

La prefactura de SIPSO tiene un descuento y un recargo **globales**, en monto o en porcentaje,
sobre el subtotal neto, sin repartirlos por línea. La factura debe llevarlos como descuento o
recargo global del SII. Hoy Faro solo tiene descuento por línea (`ItemDTE.descuento_pct` y
`descuento_monto`): `DTEInput` no los recibe, `calcular_totales` no los considera y el XML no
escribe `DscRcgGlobal`.

## Lo que dice el SII

Fuente: *Formato DTE* v2.5 (2026-02), sección "D.- Información de descuentos o recargos", y el
XSD (`core/xsd/DTE_v10.xsd`, `DscRcgGlobal`, 0 a 20 por documento).

- **Orden en el XML**: después de `Detalle` (y `SubTotInfo`) y antes de `Referencia`.
- Campos: `NroLinDR` (1 a 20), `TpoMov` (`D` o `R`), `GlosaDR` (opcional, 45), `TpoValor` (`%` o
  `$`), `ValorDR` (16 enteros y 2 decimales), `IndExeDR` (opcional: 1 = afecta a ítems exentos o
  no afectos, 2 = no facturable).
- "Aumentan o disminuyen la base del impuesto": los totales del `Encabezado` ya llevan su efecto.
- Con ítems afectos y exentos en el mismo documento: el descuento que afecta solo a los afectos
  va **sin** `IndExeDR`; el que afecta solo a los exentos, con `IndExeDR=1`; si afecta a los dos,
  van dos líneas, una por grupo.
- Aplica a facturas (33, 34), guías (52) y notas (56, 61): en el XSD los cinco comparten el mismo
  `Documento` (`TipoDTE` de tipo `DTEType`), y el `DscRcgGlobal` está dentro de él; la tabla del
  Formato DTE lo marca para FACT, FACT EXENTA, GUÍA, NC y ND. Cada tipo se emite en las pruebas y
  la emisión lo valida contra el XSD. Las boletas (39, 41) usan otro esquema (`EnvioBOLETA`,
  `core/boleta.py`).

## Entrada

```json
"descuentos_recargos": [
  {"tipo": "D", "glosa": "Descuento comercial", "tipo_valor": "%", "valor": 10},
  {"tipo": "R", "glosa": "Recargo por urgencia", "tipo_valor": "$", "valor": 25000}
]
```

- Lista opcional en `DTEInput`, máximo 20. Sin ella, todo queda igual que hoy (misma huella de
  idempotencia, mismo XML, corpus dorado intacto).
- `tipo`: `D` o `R`. `tipo_valor`: `%` o `$`. `glosa`: opcional, hasta 45 caracteres.
- `valor` mayor que 0. En `%`, hasta 100 y hasta 2 decimales. En `$`, entero (pesos).

## Cálculo (igual al de SIPSO)

- **Base** = suma de los montos netos de las líneas del grupo: afectas en 33/52/56/61, exentas en 34.
- Cada entrada se calcula **sobre la base**, no en cascada: `%` → `redondear(base × valor / 100)`
  (half-up, como las líneas); `$` → el valor.
- Neto (o exento en la 34) = base − descuentos + recargos.
- IVA = `redondear(neto × 19 / 100)`, solo en documentos afectos. Total = neto + exento + IVA.
- Neto (o exento) resultante negativo → **422 `validacion`**, antes de reservar folio.

## XML

```xml
<DscRcgGlobal>
  <NroLinDR>1</NroLinDR><TpoMov>D</TpoMov><GlosaDR>Descuento comercial</GlosaDR>
  <TpoValor>%</TpoValor><ValorDR>10</ValorDR>
</DscRcgGlobal>
```

- Uno por entrada, numerados desde 1, en el orden recibido. En la 34, con `IndExeDR=1`.
- `ValorDR` sin decimales si es entero (`10`), con los que traiga si no (`12.5`).
- Es la segunda excepción acotada a "la generación del XML no se toca" (la primera fue `CodRef`,
  [`01-referencias-oc-hes.md`](01-referencias-oc-hes.md)): se agrega un bloque en su lugar del
  XSD; la firma y el sobre (L2) no cambian.

## Decisiones

| # | Decisión | Estado |
|---|---|---|
| D1 | Entrada, cálculo y XML como arriba (pedido de SIPSO). | acordada |
| D2 | **Un solo cálculo**: `calcular_totales(items, tipo_dte, descuentos_recargos=None)` y un atajo `totales_de(dte_input)`. Todos los llamadores que tienen el `DTEInput` (generador del XML, TED, PDF, previsualizar, emisión, rutas `/dte/generar*`) pasan a `totales_de`; así `previsualizar` y `emitir` dan lo mismo por construcción. | propuesta |
| D3 | **Notas 56/61 y guía 52 también los aceptan** (una nota que anula una factura con descuento repite sus montos). Mismo `Documento` del XSD que la factura; cada tipo se prueba contra el XSD. | acordada |
| D4 | **Solo los casos de la spec; cualquier mezcla es 422.** Factura 33: todos los ítems afectos. Factura 34: exenta. Guía y notas: todos los ítems afectos (sin `IndExeDR`) o todos exentos (`IndExeDR=1`). Un documento con ítems afectos y exentos **sin** descuento/recargo sigue como antes. | acordada |
| D5 | **Boletas 39/41: 422** si traen `descuentos_recargos`. | acordada |
| D6 | `totales` en la respuesta de `emitir`: **no se implementó** (quedó sin respuesta). `emitir` devuelve `monto_total` y `previsualizar` el desglose completo. | pendiente |
| D7 | Neto (o exento) resultante **cero o negativo: 422**. | acordada |
| D8 | El PDF muestra "Subtotal", cada descuento (con signo menos) y recargo con su glosa y, si es %, el porcentaje; después Neto/Exento, IVA y Total. | hecha |
| D9 | `core/dte_xml.py` lee `DscRcgGlobal` de vuelta, para que regenerar el PDF desde el XML (`POST /dte/documentos/{id}/pdf`) dé los mismos totales. | hecha |
| D10 | `valor`: en `%`, hasta 100 y 2 decimales; en `$`, entero; hasta 20 entradas; `glosa` hasta 45. | acordada |

## Fases

### F1 — Modelo y cálculo ✅
- `DescuentoRecargoModel` y `DTEInput.descuentos_recargos` (`core/dte.py`), con validadores.
- `calcular_totales` con descuentos y recargos; `totales_de(dte_input)`; reemplazo en los
  llamadores (`core/dte.py`, `core/orchestrator.py`, `core/preview.py`, `core/pdf_gen.py`,
  `core/servicios/emision.py`, `api/routes/dte.py`).
- Validación en `DTEInput` (validador del modelo): boletas, mezcla, neto ≤ 0. Corre al recibir el
  JSON, así que `emitir` y `previsualizar` responden 422 antes de reservar folio.
- **Aceptación:** pruebas unitarias del cálculo con los ejemplos de SIPSO; sin descuentos, los
  totales y la huella no cambian.

### F2 — XML ✅
- `_agregar_descuento_recargo` en `GeneradorDTE`, entre `Detalle` y `Referencia`.
- `core/dte_xml.py` lee `DscRcgGlobal`.
- **Aceptación:** una 33 con un descuento en % y un recargo en $ y una 34 con un descuento validan
  contra el XSD (la emisión lo exige); corpus dorado 15/15 idéntico; `test_sobre.py` donde se pueda.

### F3 — PDF ✅
- Líneas de descuento y recargo en el PDF carta.
- **Aceptación:** mismas entradas → mismo total en `previsualizar` y `emitir`; PDF con las líneas.

### F4 — Documentación y flujos ✅
- `http/flujos/07-descuento-recargo.http`: 33 con descuento % + recargo $, 34 con descuento,
  neto negativo → 422 sin gastar folio.
- [`INTEGRACION.md`](../../deploy/INTEGRACION.md) y `http/api/` regenerado.

### F5 — Verificación en certificación (pendiente, como la de referencias)
- Emitir en certificación una 33 y una 34 con descuento/recargo global y confirmar
  `ACEPTADOS: 1` por el despacho (no por `EPR`, L3). Requiere folios T33/T34 de certificación.

## Pruebas

`tests/api/test_descuento_recargo.py`: cálculo (ejemplos de SIPSO, no cascada, half-up, exenta),
formato y casos fuera de la spec (422), emisión de 33, 34, 52, 56 y 61 contra el XSD con el orden
de los elementos y el `MNT` del TED, 422 sin gastar folio, previsualizar = emitir, lectura de
vuelta y PDF regenerado. Corpus dorado 15/15 sin cambios.

## Avance
- 2026-12-03 — Propuesta escrita a partir del pedido de SIPSO.
- 2026-12-03 — Decisiones cerradas con el usuario (D3, D4, D5, D7, D10) e implementación F1–F4.
