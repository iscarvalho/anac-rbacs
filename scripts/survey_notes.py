"""Count the different shapes of amendment notes across the corpus."""

import re
import sys
from collections import Counter
from pathlib import Path

from anac_rbacs.extraction import read_lines, remove_page_furniture

NOTE_PATTERN = re.compile(r"\(([^()]*?Resolução[^()]*?)\)")
DIGITS = re.compile(r"\d+")


def main(paths: list[Path]) -> None:
    shapes: Counter[str] = Counter()
    for path in paths:
        lines = remove_page_furniture(read_lines(path))
        text = " ".join(line.text for line in lines)
        for note in NOTE_PATTERN.findall(text):
            shapes[DIGITS.sub("#", note)] += 1

    for shape, count in shapes.most_common():
        print(f"{count:5} | {shape}")


if __name__ == "__main__":
    main([Path(arg) for arg in sys.argv[1:]])
