"""Classify and assemble RBAC lines into citable provisions."""

import re
import string
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from anac_rbacs.extraction import Line
from anac_rbacs.models import AmendmentAction, AmendmentNote, NoteScope, Provision

SUBPART_PATTERN = re.compile(r"^SUBPARTE\s+(?P<letter>[A-Z]{1,2})\b")
APPENDIX_PATTERN = re.compile(r"^AP[ÊE]NDICE\s+(?P<letter>[A-Z]{1,2})\b")
# "121.135", "121.590a" and appendix sections such as "A135.1".
SECTION_PATTERN = re.compile(r"^(?P<number>[A-Z]?\d+\.\d+[a-z]?)\s+(?P<title>\S.*)$")
_MARKER = r"\((?:[a-z]{1,7}|\d{1,2}|[A-Z])\)"
# One or more markers at the start of a line: "(a) ..." or "(a)(1) ...".
PARAGRAPH_PATTERN = re.compile(rf"^(?P<markers>(?:{_MARKER})+)\s+(?P<rest>.*)$")
MARKER_PATTERN = re.compile(r"\(([^()]+)\)")


class LineKind(StrEnum):
    SUBPART = "subpart"
    APPENDIX = "appendix"
    SECTION = "section"
    PARAGRAPH = "paragraph"
    TEXT = "text"


def classify(line: Line) -> LineKind:
    if line.starts_bold and SUBPART_PATTERN.match(line.text):
        return LineKind.SUBPART
    if line.starts_bold and APPENDIX_PATTERN.match(line.text):
        return LineKind.APPENDIX
    if line.starts_bold and SECTION_PATTERN.match(line.text):
        return LineKind.SECTION
    if PARAGRAPH_PATTERN.match(line.text):
        return LineKind.PARAGRAPH
    return LineKind.TEXT


LETTERS = tuple(string.ascii_lowercase)
DIGITS = tuple(str(number) for number in range(1, 100))


def _roman(number: int) -> str:
    tens, units = divmod(number, 10)
    unit_numerals = ("", "i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix")
    return "x" * tens + unit_numerals[units]


ROMANS = tuple(_roman(number) for number in range(1, 40))
UPPERCASE = tuple(string.ascii_uppercase)

LEVELS: tuple[tuple[str, ...], ...] = (LETTERS, DIGITS, ROMANS, UPPERCASE)


def _is_next(marker: str, previous: str | None, sequence: Sequence[str]) -> bool:
    """True if `marker` starts `sequence` (no previous) or comes right after `previous`."""
    if previous is None:
        return marker == sequence[0]
    if previous not in sequence:
        return False
    position = sequence.index(previous) + 1
    return position < len(sequence) and sequence[position] == marker


def _candidate_paths(path: tuple[str, ...], marker: str) -> list[tuple[str, ...]]:
    """Every path `marker` could produce after `path`, deepest first."""
    levels = [
        level
        for level, sequence in enumerate(LEVELS)
        if level <= len(path)
        and _is_next(marker, path[level] if level < len(path) else None, sequence)
    ]
    return [(*path[:level], marker) for level in sorted(levels, reverse=True)]


def next_path(path: tuple[str, ...], marker: str, following: str | None = None) -> tuple[str, ...]:
    """Return the paragraph path after reading `marker`, given the current `path`.

    (i), (v) and (x) can be letters or roman numerals. When both readings fit, the marker of
    the next paragraph (`following`) breaks the tie; without it, the deeper roman reading wins.
    """
    candidates = _candidate_paths(path, marker)
    if not candidates:
        raise ValueError(f"marker ({marker}) does not continue path {path}")
    if following is not None:
        for candidate in candidates:
            if _candidate_paths(candidate, following):
                return candidate
    return candidates[0]


NOTE_PATTERN = re.compile(
    r"\(\s*"
    r"(?:(?P<scope>Título\s+da\s+Subparte|Subparte|Seção|Título)\s+(?:com\s+)?)?"
    r"(?P<action>redação\s+dada|incluíd[oa]|revogad[oa])"
    r"\s+pela\s+"
    r"(?P<resolution>Resolução\s+nº\s+\d+,\s+de\s+\d{2}\.\d{2}\.\d{4})"
    r"\s*\)",
    re.IGNORECASE,
)
# The opening of a note, which may continue on the next line (used to split headings).
NOTE_START_PATTERN = re.compile(
    r"\(\s*"
    r"(?:(?:Título\s+da\s+Subparte|Subparte|Seção|Título)\s+(?:com\s+)?)?"
    r"(?:redação\s+dada|incluíd[oa]|revogad[oa])\b",
    re.IGNORECASE,
)
LINK_PATTERN = re.compile(r"\((?:\.\./|https?://)[^)]*\)")
WHITESPACE = re.compile(r"\s+")

_SCOPES = {
    "título da subparte": NoteScope.SUBPART_TITLE,
    "subparte": NoteScope.SUBPART,
    "seção": NoteScope.SECTION,
    "título": NoteScope.TITLE,
}


def _normalize(text: str) -> str:
    return WHITESPACE.sub(" ", text).strip()


def _to_note(match: re.Match[str]) -> AmendmentNote:
    action_text = match["action"].lower()
    if action_text.startswith("redação"):
        action = AmendmentAction.AMENDED
    elif action_text.startswith("incluíd"):
        action = AmendmentAction.INSERTED
    else:
        action = AmendmentAction.REVOKED

    scope_text = match["scope"]
    scope = _SCOPES[_normalize(scope_text).lower()] if scope_text else NoteScope.PROVISION

    return AmendmentNote(action=action, scope=scope, resolution=_normalize(match["resolution"]))


def clean_text(text: str) -> tuple[str, tuple[AmendmentNote, ...]]:
    """Strip links and amendment notes from raw text, returning the notes separately."""
    without_links = LINK_PATTERN.sub("", text)
    notes = tuple(_to_note(match) for match in NOTE_PATTERN.finditer(without_links))
    cleaned = NOTE_PATTERN.sub("", without_links)
    return _normalize(cleaned), notes


@dataclass(frozen=True, slots=True)
class ParseWarning:
    """A line the parser could not place in the paragraph hierarchy."""

    page: int
    text: str
    reason: str


@dataclass(frozen=True, slots=True)
class ParseResult:
    provisions: list[Provision]
    warnings: list[ParseWarning]


@dataclass
class _Draft:
    """A provision still being read: text lines accumulate until the next boundary."""

    subpart: str | None
    section: str
    section_title: str
    path: tuple[str, ...]
    page: int
    parts: list[str] = field(default_factory=list)


def _match(pattern: re.Pattern[str], text: str) -> re.Match[str]:
    match = pattern.match(text)
    if match is None:
        raise ValueError(f"expected {pattern.pattern!r} to match {text!r}")
    return match


def _split_heading_title(title: str) -> tuple[str, str]:
    """Split "Title (Redação dada pela ..." into the title and the trailing note text."""
    note = NOTE_START_PATTERN.search(title)
    if note is None:
        return title.strip(), ""
    return title[: note.start()].strip(), title[note.start() :]


def _markers(line: Line) -> list[str]:
    return MARKER_PATTERN.findall(_match(PARAGRAPH_PATTERN, line.text)["markers"])


# Text that ends a sentence (or a list item) before a new paragraph may start.
_SENTENCE_END = re.compile(r"(?:[.:;\]]|;\s*(?:e|ou))$")
_MARKER_AT_END = re.compile(rf"{_MARKER}$")
# Words that, at the end of a line, announce a reference such as "parágrafo (a)(2)".
_REFERENCE_CUE = re.compile(
    r"(?:\b(?:parágrafos?|alíneas?|incisos?|itens?|seção|seções|RBAC|nº|e|ou|a|até"
    r"|d[aeo]s?|n[ao]s?|pel[ao]s?)|\d+\.\d+[a-z]?|" + _MARKER + r")$",
    re.IGNORECASE,
)


def _is_open(text: str) -> bool:
    """True when `text` stops mid-sentence, so the next line must continue it."""
    text = text.rstrip()
    if not text:
        return False
    if _MARKER_AT_END.search(text):
        return True  # "... parágrafo (a)" continues with "(2) desta seção"
    if text.endswith(")"):
        return False  # an amendment note or a link closes the paragraph
    return _SENTENCE_END.search(text) is None


def _following_marker(kinds: Sequence[LineKind], lines: Sequence[Line], start: int) -> str | None:
    """The first marker of the next paragraph line, within the current section."""
    for index in range(start, len(lines)):
        if kinds[index] in (LineKind.SECTION, LineKind.SUBPART, LineKind.APPENDIX):
            return None
        if kinds[index] is LineKind.PARAGRAPH:
            return _markers(lines[index])[0]
    return None


def parse_provisions(lines: Sequence[Line], *, rbac: str, amendment: int) -> ParseResult:
    """Assemble a clean line stream into citable provisions.

    Lines that look like paragraphs but cannot be placed (cross-references wrapped onto a new
    line, tables, numbering errors in the source) are kept as text of the current provision.
    The ones not explained by a wrapped reference are reported as warnings.
    """
    provisions: list[Provision] = []
    warnings: list[ParseWarning] = []
    subpart: str | None = None
    section: tuple[str, str] | None = None  # (number, title) of the section being read
    path: tuple[str, ...] = ()
    draft: _Draft | None = None
    kinds = [classify(line) for line in lines]

    def flush() -> None:
        nonlocal draft
        if draft is not None:
            text, notes = clean_text(" ".join(draft.parts))
            if text or notes:
                provisions.append(
                    Provision(
                        rbac=rbac,
                        amendment=amendment,
                        subpart=draft.subpart,
                        section=draft.section,
                        section_title=draft.section_title,
                        path=draft.path,
                        text=text,
                        amended_by=notes,
                        page=draft.page,
                    )
                )
        draft = None

    for index, (line, kind) in enumerate(zip(lines, kinds, strict=True)):
        if kind is LineKind.SUBPART:
            flush()
            subpart = _match(SUBPART_PATTERN, line.text)["letter"]
            section = None

        elif kind is LineKind.APPENDIX:
            flush()
            subpart = None  # appendix sections ("A135.1") carry the appendix in their number
            section = None

        elif kind is LineKind.SECTION:
            flush()
            heading = _match(SECTION_PATTERN, line.text)
            title, note_text = _split_heading_title(heading["title"])
            section = (heading["number"], title)
            path = ()
            # A note on the heading may wrap onto the next line, so it joins the section's own
            # text, where clean_text() turns it into metadata.
            parts = [note_text] if note_text else []
            draft = _Draft(subpart, section[0], section[1], path, line.page, parts)

        elif section is None:
            continue  # cover, summary, subpart titles: nothing citable yet

        elif kind is LineKind.PARAGRAPH:
            previous_text = " ".join(draft.parts) if draft else ""
            wrapped_reference = _is_open(previous_text) and bool(
                _REFERENCE_CUE.search(previous_text.rstrip())
            )
            new_path = (
                None if wrapped_reference else _place(path, _markers(line), lines, kinds, index)
            )

            if new_path is None:
                if not wrapped_reference and not _is_open(previous_text):
                    warnings.append(ParseWarning(line.page, line.text, f"cannot follow {path}"))
                if draft is not None:
                    draft.parts.append(line.text)
                continue

            flush()
            path = new_path
            rest = _match(PARAGRAPH_PATTERN, line.text)["rest"]
            draft = _Draft(subpart, section[0], section[1], path, line.page, [rest])

        elif draft is not None:
            draft.parts.append(line.text)

    flush()
    return ParseResult(provisions, warnings)


def _place(
    path: tuple[str, ...],
    markers: list[str],
    lines: Sequence[Line],
    kinds: Sequence[LineKind],
    index: int,
) -> tuple[str, ...] | None:
    """Apply every marker of a line to `path`, or return None if any of them does not fit."""
    following = _following_marker(kinds, lines, index + 1)
    try:
        for position, marker in enumerate(markers):
            is_last = position == len(markers) - 1
            path = next_path(path, marker, following if is_last else markers[position + 1])
    except ValueError:
        return None
    return path
