"""Download the corpus PDFs declared in the manifest, verifying their checksums."""

import hashlib
from pathlib import Path

import httpx

from anac_rbacs.manifest import load_manifest
from anac_rbacs.models import DocumentVersion

RAW_DIR = Path("data/raw")


class ChecksumMismatchError(Exception):
    """The server returned a file that is not the one declared in the manifest."""


def _sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def ensure_document(
    document: DocumentVersion, client: httpx.Client, raw_dir: Path = RAW_DIR
) -> bool:
    """Make sure the PDF is on disk and matches the manifest. Returns True if downloaded."""
    target = raw_dir / document.file_name
    if target.exists() and _sha256(target.read_bytes()) == document.sha256:
        return False

    response = client.get(str(document.source_url))
    response.raise_for_status()
    if _sha256(response.content) != document.sha256:
        raise ChecksumMismatchError(f"{document.source_url} does not match the manifest")

    raw_dir.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".part")
    partial.write_bytes(response.content)
    partial.replace(target)
    return True


def main() -> None:
    with httpx.Client(follow_redirects=True, timeout=60) as client:
        for document in load_manifest().documents:
            downloaded = ensure_document(document, client)
            print(f"{document.file_name}: {'downloaded' if downloaded else 'up to date'}")


if __name__ == "__main__":
    main()
