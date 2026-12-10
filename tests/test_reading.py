import psycopg
import pytest

from anac_rbacs.indexing import load_document
from anac_rbacs.reading import CitationRef, is_ancestor, is_within, parse_citation, read_excerpt
from tests.test_indexing import PROVISIONS, make_document


@pytest.mark.parametrize(
    ("citation", "expected"),
    [
        ("RBAC 121.135(a)(2)", CitationRef("121", "121.135", ("a", "2"))),
        ("121.135(a)", CitationRef("121", "121.135", ("a",))),
        ("rbac 121.135", CitationRef("121", "121.135", ())),
        ("RBAC 121.135 (a)", CitationRef("121", "121.135", ("a",))),
        ("RBAC 121.590a(b)", CitationRef("121", "121.590a", ("b",))),
        ("RBAC 135, A135.1(a)", CitationRef("135", "A135.1", ("a",))),
    ],
)
def test_citations_in_the_forms_agents_write_them(citation: str, expected: CitationRef) -> None:
    assert parse_citation(citation) == expected


@pytest.mark.parametrize("citation", ["", "manuais", "RBAC 121", "121.135(a"])
def test_anything_else_is_rejected_with_the_expected_form(citation: str) -> None:
    with pytest.raises(ValueError, match="RBAC 121.135"):
        parse_citation(citation)


def test_parents_are_strictly_shorter_prefixes() -> None:
    assert is_ancestor((), ("a", "2"))
    assert is_ancestor(("a",), ("a", "2"))
    assert not is_ancestor(("a", "2"), ("a", "2"))  # itself is not a parent
    assert not is_ancestor(("b",), ("a", "2"))


def test_within_includes_the_target_and_its_sub_items() -> None:
    assert is_within(("a",), ("a",))
    assert is_within(("a", "1"), ("a",))
    assert not is_within(("b",), ("a",))
    assert is_within(("b", "1"), ())  # an empty target is the whole section


def test_excerpt_has_the_parent_as_context_and_the_cited_item(
    connection: psycopg.Connection,
) -> None:
    load_document(connection, make_document(), PROVISIONS)

    excerpt = read_excerpt(connection, parse_citation("RBAC 121.135(a)(2)"))

    assert excerpt is not None
    assert [p.citation for p in excerpt.context] == ["RBAC 121.135(a)"]
    assert [p.citation for p in excerpt.provisions] == ["RBAC 121.135(a)(2)"]
    assert excerpt.section_title == "Conteúdo do sistema de manuais"


def test_excerpt_of_a_paragraph_lists_all_its_sub_items_in_order(
    connection: psycopg.Connection,
) -> None:
    load_document(connection, make_document(), PROVISIONS)

    excerpt = read_excerpt(connection, parse_citation("RBAC 121.135(a)"))

    assert excerpt is not None
    assert [p.citation for p in excerpt.provisions] == [
        "RBAC 121.135(a)",
        "RBAC 121.135(a)(1)",
        "RBAC 121.135(a)(2)",
    ]


@pytest.mark.parametrize("citation", ["RBAC 121.135(a)(9)", "RBAC 121.999"])
def test_a_provision_that_does_not_exist_gives_none(
    connection: psycopg.Connection, citation: str
) -> None:
    load_document(connection, make_document(), PROVISIONS)

    assert read_excerpt(connection, parse_citation(citation)) is None
