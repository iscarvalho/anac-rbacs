from pathlib import Path

import pytest

from anac_rbacs.extraction import Line, read_lines, remove_page_furniture

RBAC_121_EM_25 = Path("data/raw/rbac-121-em-25.pdf")

requires_corpus = pytest.mark.skipif(
    not RBAC_121_EM_25.exists(), reason="raw PDFs are not versioned"
)


def test_furniture_is_removed_but_repeated_notes_at_varying_positions_survive() -> None:
    lines = []
    for page in range(1, 5):
        lines.append(
            Line(page=page, top=16.2, text=f"06/05/2026 RBAC 121 EMD 25 page {page}", is_bold=False)
        )
        lines.append(
            Line(
                page=page,
                top=100.0 + page * 10,
                text="(Redação dada pela Resolução nº 526)",
                is_bold=False,
            )
        )

    remaining = remove_page_furniture(lines)

    assert [line.text for line in remaining] == ["(Redação dada pela Resolução nº 526)"] * 4


@requires_corpus
def test_section_heading_is_bold_in_body_but_not_in_summary(rbac_121_lines: list[Line]) -> None:
    matches = [
        line for line in rbac_121_lines if line.text == "121.135 Conteúdo do sistema de manuais"
    ]

    assert [(line.page, line.is_bold) for line in matches] == [(3, False), (16, True)]


@requires_corpus
def test_real_pdf_has_no_browser_header_or_footer_left(rbac_121_lines: list[Line]) -> None:
    lines = remove_page_furniture(rbac_121_lines)

    texts = [line.text for line in lines]
    assert not any(text.startswith("https://www.anac.gov.br") for text in texts)
    assert not any("Agência Nacional de Aviação Civil ANAC" in text for text in texts)
    assert "121.135 Conteúdo do sistema de manuais" in texts


@pytest.fixture(scope="module")
def rbac_121_lines() -> list[Line]:
    return read_lines(RBAC_121_EM_25)
