import re

import pytest

from anac_rbacs.extraction import Line, remove_page_furniture
from anac_rbacs.models import AmendmentAction, AmendmentNote, NoteScope
from anac_rbacs.parsing import (
    SECTION_PATTERN,
    LineKind,
    classify,
    clean_text,
    next_path,
    parse_provisions,
)
from tests.conftest import CorpusDocument


def make_line(text: str, *, starts_bold: bool = False) -> Line:
    return Line(page=1, top=100.0, text=text, starts_bold=starts_bold)


@pytest.mark.parametrize(
    ("text", "starts_bold", "expected"),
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
        ("121.590a Transporte de armas a bordo", True, LineKind.SECTION),
        ("A135.1 Aplicabilidade", True, LineKind.SECTION),
        ("APÊNDICE A DO RBAC Nº 135", True, LineKind.APPENDIX),
        ("(xviii) um conjunto de pesca; e", False, LineKind.PARAGRAPH),
        ("(a)(1) Aplicabilidade. Esta seção aplica-se", False, LineKind.PARAGRAPH),
    ],
)
def test_classify(text: str, starts_bold: bool, expected: LineKind) -> None:
    assert classify(make_line(text, starts_bold=starts_bold)) == expected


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
    ("path", "marker", "following", "expected"),
    [
        pytest.param(("h", "1"), "i", "1", ("i",), id="letter-when-a-digit-follows"),
        pytest.param(("h", "1"), "i", "ii", ("h", "1", "i"), id="roman-when-ii-follows"),
        pytest.param(("h", "1"), "i", "j", ("i",), id="letter-when-next-letter-follows"),
    ],
)
def test_next_path_uses_the_following_marker_to_break_ties(
    path: tuple[str, ...], marker: str, following: str, expected: tuple[str, ...]
) -> None:
    assert next_path(path, marker, following) == expected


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


RES_526 = "Resolução nº 526, de 06.08.2019"


@pytest.mark.parametrize(
    ("note", "action", "scope"),
    [
        ("Redação dada pela", AmendmentAction.AMENDED, NoteScope.PROVISION),
        ("Seção com redação dada pela", AmendmentAction.AMENDED, NoteScope.SECTION),
        ("Incluído pela", AmendmentAction.INSERTED, NoteScope.PROVISION),
        ("Seção incluída pela", AmendmentAction.INSERTED, NoteScope.SECTION),
        ("Revogado pela", AmendmentAction.REVOKED, NoteScope.PROVISION),
        ("Subparte com redação dada pela", AmendmentAction.AMENDED, NoteScope.SUBPART),
        (
            "Título da Subparte com redação dada pela",
            AmendmentAction.AMENDED,
            NoteScope.SUBPART_TITLE,
        ),
        ("Título com redação dada pela", AmendmentAction.AMENDED, NoteScope.TITLE),
        ("Subparte incluída pela", AmendmentAction.INSERTED, NoteScope.SUBPART),
    ],
)
@pytest.mark.corpus
def test_clean_text_recognizes_every_note_shape_in_the_corpus(
    note: str, action: AmendmentAction, scope: NoteScope
) -> None:
    text, notes = clean_text(f"ter uma composição que facilite revisões. ({note} {RES_526})")

    assert text == "ter uma composição que facilite revisões."
    assert notes == (AmendmentNote(action=action, scope=scope, resolution=RES_526),)


def test_clean_text_handles_notes_and_links_broken_across_lines() -> None:
    raw = (
        "ainda, o contido no COA. (Redação dada pela Resolução nº 526, de "
        "06.08.2019) (../../../resolucoes/2019/resolucao- no-526-06-08-2019)"
    )

    text, notes = clean_text(raw)

    assert text == "ainda, o contido no COA."
    assert [note.resolution for note in notes] == [RES_526]


def bold(text: str) -> Line:
    return make_line(text, starts_bold=True)


def test_parse_provisions_builds_citations_text_and_notes() -> None:
    lines = [
        make_line("121.135 Conteúdo do sistema de manuais"),  # summary entry: not bold
        bold("SUBPARTE G"),
        bold("REQUISITOS DO SISTEMA DE MANUAIS"),
        bold("121.131 Aplicabilidade"),
        make_line("Esta subparte estabelece requisitos"),
        make_line("para os detentores de certificado."),
        bold("121.135 Conteúdo do sistema de manuais"),
        make_line("(a) Cada sistema de manuais deve:"),
        make_line("(1) conter instruções necessárias;"),
        make_line("(2) facilitar revisões; (Redação dada pela Resolução nº 526, de"),
        make_line("06.08.2019) (../../../resolucoes/2019/resolucao-no-526-06-08-2019)"),
    ]

    result = parse_provisions(lines, rbac="121", amendment=25)

    assert [(p.citation, p.text) for p in result.provisions] == [
        ("RBAC 121.131", "Esta subparte estabelece requisitos para os detentores de certificado."),
        ("RBAC 121.135(a)", "Cada sistema de manuais deve:"),
        ("RBAC 121.135(a)(1)", "conter instruções necessárias;"),
        ("RBAC 121.135(a)(2)", "facilitar revisões;"),
    ]
    assert result.provisions[-1].amended_by[0].resolution == "Resolução nº 526, de 06.08.2019"
    assert {p.subpart for p in result.provisions} == {"G"}
    assert result.warnings == []


def test_heading_note_becomes_section_metadata_even_when_it_wraps() -> None:
    lines = [
        bold("121.439 Experiência recente (Redação dada pela Resolução nº 673, de"),
        make_line("25.04.2022) (../../../resolucoes/2022/resolucao-673)"),
        make_line("(a) Nenhum detentor de certificado pode empregar uma pessoa."),
    ]

    provisions = parse_provisions(lines, rbac="121", amendment=25).provisions

    section, paragraph = provisions
    assert (section.section_title, section.text) == ("Experiência recente", "")
    assert section.amended_by[0].resolution == "Resolução nº 673, de 25.04.2022"
    assert paragraph.citation == "RBAC 121.439(a)"


def test_wrapped_cross_reference_is_not_a_new_paragraph() -> None:
    lines = [
        bold("121.310 Equipamentos adicionais de emergência"),
        make_line("(a) Requisito geral."),
        make_line("(b) Exceto quando previsto no parágrafo"),
        make_line("(a) desta seção, cada avião deve atender:"),
        make_line("(1) primeiro item;"),
    ]

    result = parse_provisions(lines, rbac="121", amendment=25)

    assert [p.citation for p in result.provisions] == [
        "RBAC 121.310(a)",
        "RBAC 121.310(b)",
        "RBAC 121.310(b)(1)",
    ]
    assert result.provisions[1].text == (
        "Exceto quando previsto no parágrafo (a) desta seção, cada avião deve atender:"
    )
    assert result.warnings == []


def test_compound_markers_open_nested_paragraphs() -> None:
    lines = [
        bold("135.129 Assentos de saída"),
        make_line("(a)(1) Aplicabilidade. Esta seção aplica-se a todos."),
        make_line("(2) Obrigação de estabelecer a adequabilidade."),
    ]

    citations = [p.citation for p in parse_provisions(lines, rbac="135", amendment=15).provisions]

    assert citations == ["RBAC 135.129(a)(1)", "RBAC 135.129(a)(2)"]


def test_unplaceable_marker_is_kept_as_text_and_reported() -> None:
    lines = [
        bold("135.177 Equipamentos de emergência"),
        make_line("(a) Cada aeronave deve ter:"),
        make_line("(1) luvas;"),
        make_line("(1) toalha;"),  # numbering error in the source
    ]

    result = parse_provisions(lines, rbac="135", amendment=15)

    assert result.provisions[-1].text == "luvas; (1) toalha;"
    assert [(w.page, w.text) for w in result.warnings] == [(1, "(1) toalha;")]


def test_appendix_resets_subpart_and_its_sections_are_citable() -> None:
    lines = [
        bold("SUBPARTE M"),
        bold("135.1 Aplicabilidade"),
        make_line("Texto."),
        bold("APÊNDICE A DO RBAC Nº 135"),
        make_line("(1) tabela sem seção numerada"),
        bold("A135.1 Aplicabilidade"),
        make_line("(a) Este apêndice estabelece requisitos."),
    ]

    provisions = parse_provisions(lines, rbac="135", amendment=15).provisions

    assert [(p.citation, p.subpart) for p in provisions] == [
        ("RBAC 135.1", "M"),
        ("RBAC 135, A135.1(a)", None),
    ]


# --- Whole-corpus checks: run once per PDF, skipped when the PDFs are absent. ---

# An amendment note left in the text; "(incluído o pessoal ...)" is ordinary prose.
UNEXTRACTED_NOTE = re.compile(r"\([^()]*(?:dada|incluíd[oa]|revogad[oa])\s+pela\s+Resolução", re.I)


@pytest.mark.corpus
def test_corpus_every_summary_section_is_found_in_the_body(corpus_document: CorpusDocument) -> None:
    lines = remove_page_furniture(corpus_document.lines)
    first_body = next(i for i, line in enumerate(lines) if classify(line) is LineKind.SECTION)
    summary = {
        match["number"]
        for line in lines[:first_body]
        if not line.starts_bold and (match := SECTION_PATTERN.match(line.text))
    }
    body = {
        match["number"]
        for line in lines[first_body:]
        if classify(line) is LineKind.SECTION and (match := SECTION_PATTERN.match(line.text))
    }

    assert len(summary) > 150
    assert sorted(summary - body) == []


@pytest.mark.corpus
def test_corpus_parses_cleanly(corpus_document: CorpusDocument) -> None:
    result = parse_provisions(
        remove_page_furniture(corpus_document.lines),
        rbac=corpus_document.rbac,
        amendment=corpus_document.amendment,
    )
    citations = [p.citation for p in result.provisions]

    assert len(result.provisions) > 2000
    assert len(citations) == len(set(citations)), "duplicate citations"
    assert [p.citation for p in result.provisions if UNEXTRACTED_NOTE.search(p.text)] == []
    # Remaining warnings are irregularities of the source itself (tables, a repeated marker).
    assert len(result.warnings) <= 10, [(w.page, w.text[:60]) for w in result.warnings]


@pytest.mark.corpus
def test_corpus_known_provisions(rbac_121_lines: list[Line]) -> None:
    provisions = parse_provisions(
        remove_page_furniture(rbac_121_lines), rbac="121", amendment=25
    ).provisions
    by_citation = {provision.citation: provision for provision in provisions}

    assert by_citation["RBAC 121.135(a)(2)"].text == "ter uma composição que facilite revisões;"
    assert by_citation["RBAC 121.131"].text.startswith("Esta subparte estabelece requisitos")
    assert by_citation["RBAC 121.607"].section_title == (
        "Facilidades de comunicações e de navegação. Operações regulares"
    )
    assert by_citation["RBAC 121.590a(b)"].subpart == "T"
