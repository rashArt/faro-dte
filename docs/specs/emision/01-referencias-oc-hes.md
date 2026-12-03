# Emisión 01 — Referencias a documentos no tributarios (OC, HES, contrato…)

> **Estado (2026-12-02): implementada.** `core/referencias.py`, `ReferenciaModel` en
> `core/dte.py`, `_agregar_referencia`, PDF y lectura de vuelta (`core/dte_xml.py`). Pruebas en
> `tests/api/test_referencias.py`. **No verificado contra el SII:** falta emitir en certificación
> una factura con referencia `801` y `HES` y ver `ACEPTADOS: 1` (L11).

## Contexto

Muchos clientes exigen que la factura cite su **orden de compra (OC)** o su **hoja de entrada de
servicios (HES)** para pagarla. El formato del SII no tiene campos propios para eso: todo va en el
bloque `<Referencia>` del DTE, el mismo que usan las notas de crédito.

```xml
<Referencia>
  <NroLinRef>1</NroLinRef>
  <TpoDocRef>801</TpoDocRef>        <!-- qué documento: 801 = orden de compra -->
  <FolioRef>4500012345-A</FolioRef> <!-- su número -->
  <FchRef>2026-11-20</FchRef>       <!-- su fecha -->
  <RazonRef>OC cliente</RazonRef>   <!-- opcional -->
</Referencia>
```

Hasta ahora `ReferenciaModel` solo aceptaba un tipo DTE (33, 61…) como `tipo_doc_ref`, un entero
como `folio_ref`, y el XML escribía **siempre** `CodRef` (1 = anula por defecto): una OC salía
diciendo que la factura "anula" la orden.

## Lo que dice el SII

Fuente: *Formato de Documentos Tributarios Electrónicos*, versión 2.5 (2026-02), sección
"E.- Información de referencia" (`formato_dte_202602.pdf` en sii.cl). El XSD (`core/xsd/`) lo
confirma: `TpoDocRef` texto de 1 a 3, `FolioRef` texto de 1 a 18, `CodRef` opcional, hasta 40
referencias.

- **`TpoDocRef`** (3, alfanumérico):
  - **Numérico**: debe ser un código de la tabla del SII. Tributarios (30, 32, 33, 34, 35, 38, 39,
    40, 41, 43, 45, 46, 48, 50, 52, 55, 56, 60, 61, 103, 110, 111, 112) y no tributarios del rango
    800 (801 OC, 802 nota de pedido, 803 contrato, 804 resolución, 805 proceso ChileCompra, 806
    ficha ChileCompra, 807 DUS, 808 B/L, 809 AWB, 810 MIC/DTA, 811 carta de porte, 812 resolución
    SNA, 813 pasaporte, 814 certificado de depósito Bolsa Prod. Chile, 815 vale de prenda Bolsa
    Prod. Chile, 820 registro de acuerdos con plazo de pago excepcional, 821 georreferencia
    predio, 822 rol avalúo predio, 823 plan de manejo CONAF).
  - **Alfabético**: *"no hay validación y el contribuyente puede usarlo para referenciar
    documentos no tributarios y distintos de los especificados"*. Ahí entra `HES` (o `HEM`,
    `MLE`…): no hay un código oficial para la HES; cada cliente pide su convención (unos `HES`,
    otros `802`).
- **`FolioRef`** (18, alfanumérico): *"puede ser alfanumérico si se trata de un documento no
  tributario"*. Cero solo con `IndGlobal`.
- **`CodRef`** (1 anula, 2 corrige texto, 3 corrige montos): solo para notas de crédito y débito
  que anulan o corrigen otro documento.

## Decisiones

| # | Decisión |
|---|---|
| D1 | **Excepción a "la generación del XML no se toca"** (regla del fork), acotada a `_agregar_referencia`: escribe `CodRef` solo si viene. El orden de los elementos y la firma (L2) no cambian. Acordada con el usuario el 2026-12-02. |
| D2 | `tipo_doc_ref` acepta un **código numérico de la tabla del SII** o uno **alfabético de 1 a 3 letras** (en mayúsculas). Un número fuera de la tabla es 422. Faro no fija qué código usa cada cliente: lo decide la integración. |
| D3 | `folio_ref` acepta texto de hasta 18 caracteres. Para un documento **tributario** debe ser un número (si no, 422). Se conserva tal como llega: un entero sigue siendo entero, así la huella de idempotencia de lo ya emitido no cambia. |
| D4 | `codigo_ref` pasa a opcional. **Sin él**: en una nota (56/61) que referencia un documento tributario vale 1, como antes; en todo lo demás no se escribe. **Con él** sobre una referencia no tributaria: 422. |
| D5 | El PDF muestra el nombre del documento ("Orden de compra N° …", "HES N° …") y el motivo solo si hay `CodRef`. |
| D6 | Cambio en la conducta anterior: una factura que referenciaba otro documento tributario sin `codigo_ref` (por ejemplo, una guía 52) ya no lleva `CodRef=1`. Era un error: decía que la factura anulaba la guía. |

## Fases

### F1 — Modelo y XML ✅
- `core/referencias.py`: la tabla del SII y las reglas.
- `ReferenciaModel`: `tipo_doc_ref` (`int | str`), `folio_ref` (`int | str`), `codigo_ref`
  opcional, con validadores; `DTEInput` completa `codigo_ref=1` en notas.
- `_agregar_referencia` escribe `CodRef` solo si hay valor.
- `core/dte_xml.py` lee de vuelta códigos y folios alfanuméricos.
- **Aceptación:** corpus dorado 15/15 idéntico; una factura con `801` y `HES` valida contra el
  XSD y no lleva `CodRef`; los casos inválidos responden 422 sin gastar folio.

### F2 — PDF ✅
- Nombres de los códigos del rango 800 y alfabéticos en la sección de referencias.

### F3 — Verificación en certificación (pendiente)
- Emitir en certificación una factura con referencias `801` y `HES` y confirmar `ACEPTADOS: 1`
  por el veredicto del despacho (no por `EPR`, L3). Requiere folios T33 de certificación.

## Pruebas

`tests/api/test_referencias.py`: códigos válidos e inválidos, folio alfanumérico, `CodRef`
ausente en OC/HES y presente en notas, XSD de una factura con OC y HES, lectura de vuelta,
huella sin cambios para referencias numéricas. `tests/scripts/test_dorado.py` 15/15.

## Avance
- 2026-12-02 — Spec acordada e implementada (F1–F2). F3 espera folios de certificación.
