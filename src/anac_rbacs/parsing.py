"""Classify and assemble RBAC lines into citable provisions."""

import re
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
