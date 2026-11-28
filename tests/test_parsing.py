import pytest

from anac_rbacs.extraction import Line
from anac_rbacs.parsing import LineKind, classify


def make_line(text: str, *, is_bold: bool = False) -> Line:
    return Line(page=1, top=100.0, text=text, is_bold=is_bold)


@pytest.mark.parametrize(
    ("text", "is_bold", "expected"),
    [
        ("SUBPARTE G", True, LineKind.SUBPART),
        ("SUBPARTE A – GERAL", True, LineKind.SUBPART),
        ("121.135 Conteúdo do sistema de manuais", True, LineKind.SECTION),
        ("121.135 Conteúdo do sistema de manuais", False, LineKind.TEXT),  # summary entry
        ("(a) Cada sistema de manuais requerido por RBAC 121.133 deve:", False, LineKind.PARAGRAPH),
        ("(2) ter uma composição que facilite revisões;", False, LineKind.PARAGRAPH),
        ("(ii) assegurar que o piloto em comando receberá", False, LineKind.PARAGRAPH),
        ("(Redação dada pela Resolução nº 526, de 06.08.2019)", False, LineKind.TEXT),
        ("REQUISITOS DO SISTEMA DE MANUAIS", True, LineKind.TEXT),
        ("com alto grau de segurança;", False, LineKind.TEXT),
    ],
)
def test_classify(text: str, is_bold: bool, expected: LineKind) -> None:
    assert classify(make_line(text, is_bold=is_bold)) == expected
