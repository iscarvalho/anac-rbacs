"""Turn an RBAC PDF into a flat stream of text lines."""

import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import pdfplumber

_DIGITS = re.compile(r"\d+")
_KEY_PREFIX_LENGTH = 40


@dataclass(frozen=True, slots=True)
class Line:
    page: int  # 1-based
    top: float  # distance from the top of the page, in PDF points
    text: str
    starts_bold: bool  # headings may end in a regular-weight amendment note


def _is_bold(fontname: str) -> bool:
    # "BAAAAA+TimesNewRomanPS-BoldMT" -> "TimesNewRomanPS-BoldMT"
    base_name = fontname.split("+", 1)[-1]
    return "Bold" in base_name


def read_lines(pdf_path: Path) -> list[Line]:
    lines: list[Line] = []
    with pdfplumber.open(pdf_path) as pdf:
        for page_number, page in enumerate(pdf.pages, start=1):
            for raw in page.extract_text_lines():
                fonts = [char["fontname"] for char in raw["chars"] if not char["text"].isspace()]
                lines.append(
                    Line(
                        page=page_number,
                        top=raw["top"],
                        text=raw["text"],
                        starts_bold=bool(fonts) and _is_bold(fonts[0]),
                    )
                )
    return lines


def _layout_key(line: Line) -> tuple[str, int]:
    """Identify a line by the shape of its beginning and its vertical position."""
    shape = _DIGITS.sub("#", line.text)[:_KEY_PREFIX_LENGTH]
    return shape, round(line.top)


def remove_page_furniture(lines: list[Line], min_page_share: float = 0.5) -> list[Line]:
    """Drop headers and footers: lines repeated at the same spot on most pages."""
    page_count = len({line.page for line in lines})
    key_pages = {(_layout_key(line), line.page) for line in lines}
    pages_per_key = Counter(key for key, _page in key_pages)
    threshold = page_count * min_page_share
    return [line for line in lines if pages_per_key[_layout_key(line)] < threshold]
