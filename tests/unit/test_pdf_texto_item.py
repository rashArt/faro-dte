"""El texto del ítem en el PDF respeta saltos de línea y escapa el marcado de ReportLab."""
from core.pdf_gen import _texto_item


def test_saltos_de_linea_y_escape():
    texto = _texto_item("Servicios & clínicos", "Servicios clínicos\r\n\r\nPrefactura 000000123")
    assert texto == "Servicios &amp; clínicos<br/>Servicios clínicos<br/><br/>Prefactura 000000123"


def test_sin_descripcion_y_menor_que():
    assert _texto_item("Examen <a>", None) == "Examen &lt;a&gt;"
