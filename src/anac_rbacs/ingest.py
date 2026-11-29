"""Turn every manifest PDF into a JSON Lines file of provisions."""

from pathlib import Path

from anac_rbacs.download import RAW_DIR
from anac_rbacs.extraction import read_lines, remove_page_furniture
from anac_rbacs.manifest import load_manifest
from anac_rbacs.models import DocumentVersion, Provision
from anac_rbacs.parsing import ParseResult, parse_provisions

PROCESSED_DIR = Path("data/processed")


def processed_path(document: DocumentVersion, processed_dir: Path = PROCESSED_DIR) -> Path:
    return processed_dir / f"rbac-{document.rbac}-em-{document.amendment}.jsonl"


def parse_document(document: DocumentVersion, raw_dir: Path = RAW_DIR) -> ParseResult:
    lines = remove_page_furniture(read_lines(raw_dir / document.file_name))
    return parse_provisions(lines, rbac=document.rbac, amendment=document.amendment)


def write_provisions(provisions: list[Provision], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".part")
    with partial.open("w", encoding="utf-8") as file:
        for provision in provisions:
            file.write(provision.model_dump_json() + "\n")
    partial.replace(path)


def read_provisions(path: Path) -> list[Provision]:
    with path.open(encoding="utf-8") as file:
        return [Provision.model_validate_json(line) for line in file if line.strip()]


def main() -> None:
    for document in load_manifest().documents:
        result = parse_document(document)
        path = processed_path(document)
        write_provisions(result.provisions, path)
        print(f"{path}: {len(result.provisions)} provisions, {len(result.warnings)} warnings")
        for warning in result.warnings:
            print(f"  page {warning.page}: {warning.text[:80]}")


if __name__ == "__main__":
    main()
