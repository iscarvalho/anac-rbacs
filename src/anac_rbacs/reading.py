"""Read a provision by its citation, with the context around it."""

import re
from dataclasses import dataclass

import psycopg
from pydantic import BaseModel, ConfigDict

from anac_rbacs.models import AmendmentNote
from anac_rbacs.search import current_document_ids

CITATION_PATTERN = re.compile(
    r"^(?:RBAC\s*)?"  # optional "RBAC "
    r"(?:(?P<rbac>\d+)\s*,\s*)?"  # appendix form: "135, A135.1"
    r"(?P<section>[A-Z]?(?P<number>\d+)\.\d+[a-z]?)"  # "121.135", "121.590a", "A135.1"
    r"(?P<markers>(?:\s*\([^()\s]+\))*)$",  # "(a)(2)", spaces allowed before each
    re.IGNORECASE,
)
MARKER_PATTERN = re.compile(r"\(([^()]+)\)")


@dataclass(frozen=True, slots=True)
class CitationRef:
    """Where a citation points: one RBAC, one section, one path inside it."""

    rbac: str
    section: str
    path: tuple[str, ...]


def parse_citation(citation: str) -> CitationRef:
    """Read "RBAC 121.135(a)(2)" and its common variants; raise ValueError otherwise."""
    match = CITATION_PATTERN.match(citation.strip())
    if match is None:
        raise ValueError(f"not a citation: {citation!r}; expected one like 'RBAC 121.135(a)(2)'")
    return CitationRef(
        rbac=match["rbac"] or match["number"],
        section=match["section"],
        path=tuple(MARKER_PATTERN.findall(match["markers"])),
    )


def is_ancestor(path: tuple[str, ...], target: tuple[str, ...]) -> bool:
    """True if `path` holds `target`: ("a",) is an ancestor of ("a", "2"), and so is ()."""
    return len(path) < len(target) and target[: len(path)] == path


def is_within(path: tuple[str, ...], target: tuple[str, ...]) -> bool:
    """True if `path` is `target` itself or lies under it."""
    return path[: len(target)] == target


class ProvisionText(BaseModel):
    model_config = ConfigDict(frozen=True)

    citation: str
    text: str
    amended_by: tuple[AmendmentNote, ...] = ()
    page: int


class Excerpt(BaseModel):
    """A cited provision with everything under it, and the text above it for context."""

    model_config = ConfigDict(frozen=True)

    rbac: str
    amendment: int
    section: str
    section_title: str
    context: list[ProvisionText]  # the section's own text and the parent paragraphs
    provisions: list[ProvisionText]  # the cited provision first, then its sub-items in order


def read_excerpt(
    connection: psycopg.Connection, ref: CitationRef, amendment: int | None = None
) -> Excerpt | None:
    """The provision `ref` points to, or None if that amendment has no such provision."""
    documents = current_document_ids(connection, ref.rbac, amendment)
    if not documents:
        return None
    [document] = documents  # one RBAC: at most one document

    rows = connection.execute(
        "SELECT p.citation, p.path, p.text, p.amended_by, p.page, p.section_title, d.amendment"
        " FROM provisions p JOIN document_versions d ON d.id = p.document_id"
        " WHERE p.document_id = %s AND p.section = %s"
        " ORDER BY p.id",
        [document, ref.section],
    ).fetchall()

    context: list[ProvisionText] = []
    provisions: list[ProvisionText] = []
    for citation, path, text, amended_by, page, _title, _amendment in rows:
        provision = ProvisionText(citation=citation, text=text, amended_by=amended_by, page=page)
        if is_ancestor(tuple(path), ref.path):
            context.append(provision)
        elif is_within(tuple(path), ref.path):
            provisions.append(provision)

    if not provisions:
        return None  # unknown section, or a path the section does not have
    _citation, _path, _text, _notes, _page, section_title, document_amendment = rows[0]
    return Excerpt(
        rbac=ref.rbac,
        amendment=document_amendment,
        section=ref.section,
        section_title=section_title,
        context=context,
        provisions=provisions,
    )
