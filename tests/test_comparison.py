import psycopg
import pytest

from anac_rbacs.comparison import (
    ChangeKind,
    compare_amendments,
    diff_provisions,
    normalize_for_comparison,
)
from anac_rbacs.indexing import load_document
from anac_rbacs.models import AmendmentAction, AmendmentNote, NoteScope
from anac_rbacs.reading import parse_citation
from tests.test_indexing import PROVISIONS, make_document


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("permitir voá- la,", "permitir voá-la,"),
        ("parágrafo (a)(3)(i)", "parágrafo (a)(3) (i)"),
        ("sistema de  ar- condicionado", "sistema de ar-condicionado"),
    ],
)
def test_layout_differences_seen_in_the_corpus_are_not_changes(before: str, after: str) -> None:
    assert normalize_for_comparison(before) == normalize_for_comparison(after)


def test_a_real_wording_change_is_kept() -> None:
    assert normalize_for_comparison("até 30 dias") != normalize_for_comparison("até 60 dias")


def test_diff_classifies_added_changed_and_removed_in_document_order() -> None:
    old = {"RBAC 1.1(a)": "texto", "RBAC 1.1(b)": "prazo de 30 dias", "RBAC 1.2": "revogada"}
    new = {"RBAC 1.1(a)": "texto", "RBAC 1.1(b)": "prazo de 60 dias", "RBAC 1.3": "nova"}

    changes = diff_provisions(old, new)

    assert [(c.citation, c.kind) for c in changes] == [
        ("RBAC 1.1(b)", ChangeKind.CHANGED),
        ("RBAC 1.3", ChangeKind.ADDED),
        ("RBAC 1.2", ChangeKind.REMOVED),
    ]
    assert changes[0].old_text == "prazo de 30 dias"
    assert changes[2].new_text is None


def test_only_layout_differences_mean_no_changes() -> None:
    assert diff_provisions({"RBAC 1.1": "voá- la"}, {"RBAC 1.1": "voá-la"}) == []


def load_two_versions(connection: psycopg.Connection) -> None:
    """Amendment 998 has (a) and (a)(1); 999 rewords (a)(1) and inserts (a)(2) with a note."""
    first, second, third = PROVISIONS
    note = AmendmentNote(
        action=AmendmentAction.INSERTED,
        scope=NoteScope.PROVISION,
        resolution="Resolução de teste",  # the resolution of make_document()
    )
    load_document(
        connection, make_document().model_copy(update={"amendment": 998}), [first, second]
    )
    load_document(
        connection,
        make_document(),
        [
            first,
            second.model_copy(update={"text": "conter as instruções necessárias;"}),
            third.model_copy(update={"amended_by": (note,)}),
        ],
    )


def test_the_two_latest_amendments_are_compared_by_default(
    connection: psycopg.Connection,
) -> None:
    load_two_versions(connection)

    comparison = compare_amendments(connection, "121")

    assert (comparison.from_amendment, comparison.to_amendment) == (998, 999)
    assert [(c.citation, c.kind, c.declared) for c in comparison.changes] == [
        ("RBAC 121.135(a)(1)", ChangeKind.CHANGED, False),
        ("RBAC 121.135(a)(2)", ChangeKind.ADDED, True),
    ]


def test_comparison_can_be_narrowed_to_one_citation(connection: psycopg.Connection) -> None:
    load_two_versions(connection)

    comparison = compare_amendments(connection, "121", ref=parse_citation("RBAC 121.135(a)(2)"))

    assert [c.citation for c in comparison.changes] == ["RBAC 121.135(a)(2)"]


def test_an_amendment_not_loaded_is_rejected_with_the_ones_available(
    connection: psycopg.Connection,
) -> None:
    load_two_versions(connection)

    with pytest.raises(ValueError, match=r"998, 999\]"):
        compare_amendments(connection, "121", from_amendment=7)
