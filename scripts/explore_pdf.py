"""Dump an RBAC PDF page line by line, with vertical position and font names."""

import sys
from pathlib import Path

import pdfplumber


def dump_page(pdf_path: Path, page_number: int) -> None:
    with pdfplumber.open(pdf_path) as pdf:
        page = pdf.pages[page_number - 1]
        for line in page.extract_text_lines():
            fonts = {char["fontname"] for char in line["chars"]}
            print(f"{line['top']:7.1f} | {', '.join(sorted(fonts)):30.30} | {line['text']}")


def find_pages(pdf_path: Path, needle: str) -> list[int]:
    with pdfplumber.open(pdf_path) as pdf:
        return [
            index + 1
            for index, page in enumerate(pdf.pages)
            if needle in (page.extract_text() or "")
        ]


if __name__ == "__main__":
    dump_page(Path(sys.argv[1]), int(sys.argv[2]))
