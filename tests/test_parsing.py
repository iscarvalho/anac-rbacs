import pytest

from anac_rbacs.extraction import Line
from anac_rbacs.parsing import LineKind, classify, next_path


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


@pytest.mark.parametrize(
    ("path", "marker", "expected"),
    [
        ((), "a", ("a",)),
        (("a",), "1", ("a", "1")),
        (("a", "1"), "2", ("a", "2")),
        (("a", "2"), "i", ("a", "2", "i")),
        (("a", "2", "i"), "ii", ("a", "2", "ii")),
        (("a", "2", "ii"), "b", ("b",)),
        (("a", "1", "i"), "A", ("a", "1", "i", "A")),
        (("h",), "i", ("i",)),  # only the letter reading is valid
        (("i", "2"), "j", ("j",)),  # back to the letter level after a digit sublist
        (("u", "3", "iv"), "v", ("u", "3", "v")),  # roman v continues iv
        (("h", "1"), "i", ("h", "1", "i")),  # known limitation: ambiguous, roman preferred
    ],
)
def test_next_path(path: tuple[str, ...], marker: str, expected: tuple[str, ...]) -> None:
    assert next_path(path, marker) == expected


@pytest.mark.parametrize(
    ("path", "marker"),
    [
        ((), "c"),  # a list cannot start at (c)
        (("a",), "i"),  # roman needs a digit parent first
        (("a", "1"), "3"),  # skipped (2)
    ],
)
def test_next_path_rejects_out_of_sequence_markers(path: tuple[str, ...], marker: str) -> None:
    with pytest.raises(ValueError):
        next_path(path, marker)
