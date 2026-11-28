"""Classify and assemble RBAC lines into citable provisions."""

import re
import string
from collections.abc import Sequence
from enum import StrEnum

from anac_rbacs.extraction import Line

SUBPART_PATTERN = re.compile(r"^SUBPARTE\s+[A-Z]{1,2}\b")
SECTION_PATTERN = re.compile(r"^\d+\.\d+\s+\S")
PARAGRAPH_PATTERN = re.compile(r"^\(([a-z]{1,4}|\d{1,2}|[A-Z])\)\s")


class LineKind(StrEnum):
    SUBPART = "subpart"
    SECTION = "section"
    PARAGRAPH = "paragraph"
    TEXT = "text"


def classify(line: Line) -> LineKind:
    if line.is_bold and SUBPART_PATTERN.match(line.text):
        return LineKind.SUBPART
    if line.is_bold and SECTION_PATTERN.match(line.text):
        return LineKind.SECTION
    if PARAGRAPH_PATTERN.match(line.text):
        return LineKind.PARAGRAPH
    return LineKind.TEXT


LETTERS = tuple(string.ascii_lowercase)
DIGITS = tuple(str(number) for number in range(1, 100))
ROMANS = (
    "i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x",
    "xi", "xii", "xiii", "xiv", "xv", "xvi", "xvii", "xviii", "xix", "xx",
)  # fmt: skip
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


def next_path(path: tuple[str, ...], marker: str) -> tuple[str, ...]:
    """Return the paragraph path after reading `marker`, given the current `path`."""
    valid_levels = [
        level
        for level, sequence in enumerate(LEVELS)
        if level <= len(path)
        and _is_next(marker, path[level] if level < len(path) else None, sequence)
    ]
    if not valid_levels:
        raise ValueError(f"marker ({marker}) does not continue path {path}")
    level = max(valid_levels)  # ambiguous (i)/(v)/(x): prefer the deeper, roman reading
    return (*path[:level], marker)
