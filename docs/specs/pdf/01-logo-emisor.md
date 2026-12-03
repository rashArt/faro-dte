# PDF 01 — Logo de la empresa en el PDF

> **Estado (2026-12-02): implementada.** `core/logo.py`, rutas `/api/v1/empresa/logo`, dibujo en
> `core/pdf_gen.py`, pruebas `tests/api/test_logo.py`, flujo `http/flujos/06-referencias-y-logo.http`.

## Contexto

El encabezado del PDF (`core/pdf_gen.py::generar_pdf_dte`) tiene tres columnas: emisor, recuadro
con tipo y folio, y "S.I.I.". No había forma de poner el logo de la empresa. SIPSO quiere enviar el
logo que ya tiene cada empresa (`companies.path_logo`) desde su pestaña Empresa.

## Decisiones

| # | Decisión |
|---|---|
| D1 | **Un logo por empresa**, guardado como archivo en `storage/logos/<rut>.png` o `.jpg`. Sin columna ni migración: una instancia atiende a una empresa y el RUT basta. Los respaldos de `storage/` lo incluyen. |
| D2 | **Formatos PNG y JPEG**, hasta **200 KB** y **2000 × 2000 px**. Se valida el contenido con Pillow (no la extensión ni el `Content-Type`). Lo que no cumple responde **422 `logo_invalido`**, con el motivo. |
| D3 | Lo sube, ve y borra **solo el administrador** (`PUT`, `GET`, `DELETE /api/v1/empresa/logo`). `GET /api/v1/empresa` dice `tiene_logo`. |
| D4 | Se dibuja en la **columna del emisor**, sobre la razón social, escalado para caber en 6,5 × 2,2 cm sin deformarse. El recuadro del SII no se toca. **Sin logo, el PDF queda igual que antes.** |
| D5 | Aplica al PDF tamaño carta (facturas, notas, guías y la previsualización). La boleta de 80 mm no lo lleva. |
| D6 | Afecta a los PDF generados **desde que se sube**; los ya generados no cambian (se regeneran con `POST /api/v1/dte/documentos/{id}/pdf`). |

## Fases

### F1 — Subida y validación ✅
- `core/logo.py`: validar, guardar (reemplaza el anterior de otro formato), ruta y borrar.
- Rutas en `api/routes/empresa.py`.
- **Aceptación:** PNG y JPEG válidos se guardan; un GIF, un archivo corrupto, uno de más de 200 KB
  o más de 2000 px responden 422; un token recibe 403.

### F2 — Dibujo en el PDF ✅
- `generar_pdf_dte` busca el logo del RUT emisor y lo dibuja en la columna izquierda.
- **Aceptación:** el PDF de una factura con logo incluye la imagen; sin logo, igual que antes.

## Pruebas

`tests/api/test_logo.py`: subir PNG y JPEG, reemplazo, 422 por formato, tamaño, dimensiones y
archivo corrupto, 403 al token, `tiene_logo`, borrar, PDF con y sin imagen.

## Avance
- 2026-12-02 — Spec acordada e implementada (F1–F2).
