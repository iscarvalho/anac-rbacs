"""Compare two amendments of an RBAC, provision by provision."""

import re
from collections.abc import Mapping
from enum import StrEnum

import psycopg
from pydantic import BaseModel, ConfigDict

from anac_rbacs.reading import CitationRef, is_within

# Layout differences between two PDFs that do not change what the text says.
_SPLIT_HYPHEN = re.compile(r"(\w)-\s+(\w)")  # "voá- la" -> "voá-la"
_SPACED_MARKERS = re.compile(r"\)\s+\(")  # "(a) (3)" -> "(a)(3)"


def normalize_for_comparison(text: str) -> str:
    text = _SPLIT_HYPHEN.sub(r"\1-\2", text)
    text = _SPACED_MARKERS.sub(")(", text)
    return " ".join(text.split())


class ChangeKind(StrEnum):
    ADDED = "added"
    REMOVED = "removed"
    CHANGED = "changed"


class Change(BaseModel):
    model_config = ConfigDict(frozen=True)

    citation: str
    kind: ChangeKind
    old_text: str | None  # None when added
    new_text: str | None  # None when removed
    declared: bool = False  # the newer amendment's own notes mark this provision as changed


def diff_provisions(old: Mapping[str, str], new: Mapping[str, str]) -> list[Change]:
    """Changes from `old` to `new`, both mapping citation to text, in `new`'s order.

    Removed provisions come last, in `old`'s order.
    """
    changes: list[Change] = []
    for citation, new_text in new.items():
        old_text = old.get(citation)
        if old_text is None:
            changes.append(
                Change(citation=citation, kind=ChangeKind.ADDED, old_text=None, new_text=new_text)
            )
        elif normalize_for_comparison(old_text) != normalize_for_comparison(new_text):
            changes.append(
                Change(
                    citation=citation, kind=ChangeKind.CHANGED, old_text=old_text, new_text=new_text
                )
            )
    for citation, old_text in old.items():
        if citation not in new:
            changes.append(
                Change(citation=citation, kind=ChangeKind.REMOVED, old_text=old_text, new_text=None)
            )
    return changes


class Comparison(BaseModel):
    model_config = ConfigDict(frozen=True)

    rbac: str
    from_amendment: int
    to_amendment: int
    to_resolution: str  # the resolution that issued the newer amendment
    changes: list[Change]


def available_amendments(connection: psycopg.Connection, rbac: str) -> list[int]:
    rows = connection.execute(
        "SELECT amendment FROM document_versions WHERE rbac = %s ORDER BY amendment", [rbac]
    ).fetchall()
    return [row[0] for row in rows]


def _read_version(
    connection: psycopg.Connection, rbac: str, amendment: int, ref: CitationRef | None
) -> tuple[str, dict[str, str], set[str]]:
    """The amendment's resolution, its provisions (citation -> text), and the citations its
    own notes declare as changed by that resolution."""
    rows = connection.execute(
        "SELECT d.resolution, p.citation, p.section, p.path, p.text,"
        "  EXISTS ("
        "    SELECT 1 FROM jsonb_array_elements(p.amended_by) note"
        "    WHERE note->>'resolution' = d.resolution"
        "  ) AS declared"
        " FROM provisions p JOIN document_versions d ON d.id = p.document_id"
        " WHERE d.rbac = %s AND d.amendment = %s"
        " ORDER BY p.id",
        [rbac, amendment],
    ).fetchall()

    resolution = ""
    texts: dict[str, str] = {}
    declared: set[str] = set()
    for row_resolution, citation, section, path, text, is_declared in rows:
        resolution = row_resolution
        if ref is not None and (section != ref.section or not is_within(tuple(path), ref.path)):
            continue
        texts[citation] = text
        if is_declared:
            declared.add(citation)
    return resolution, texts, declared


def compare_amendments(
    connection: psycopg.Connection,
    rbac: str,
    from_amendment: int | None = None,
    to_amendment: int | None = None,
    ref: CitationRef | None = None,
) -> Comparison:
    """What changed in `rbac` between two amendments, optionally within one citation.

    By default, compares the two latest amendments loaded.
    """
    amendments = available_amendments(connection, rbac)
    if len(amendments) < 2:
        raise ValueError(f"RBAC {rbac} has {len(amendments)} amendment(s) loaded; need two")
    to_amendment = amendments[-1] if to_amendment is None else to_amendment
    from_amendment = amendments[-2] if from_amendment is None else from_amendment
    for amendment in (from_amendment, to_amendment):
        if amendment not in amendments:
            raise ValueError(f"RBAC {rbac} amendment {amendment} is not loaded; have {amendments}")

    _old_resolution, old, _old_declared = _read_version(connection, rbac, from_amendment, ref)
    to_resolution, new, declared = _read_version(connection, rbac, to_amendment, ref)
    changes = [
        change.model_copy(update={"declared": change.citation in declared})
        for change in diff_provisions(old, new)
    ]
    return Comparison(
        rbac=rbac,
        from_amendment=from_amendment,
        to_amendment=to_amendment,
        to_resolution=to_resolution,
        changes=changes,
    )
