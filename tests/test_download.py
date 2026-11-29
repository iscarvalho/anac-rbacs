import hashlib
from pathlib import Path

import httpx
import pytest

from anac_rbacs.download import ChecksumMismatchError, ensure_document
from anac_rbacs.models import DocumentVersion

PDF_BYTES = b"%PDF-1.7 fake corpus file"


def make_document(content: bytes = PDF_BYTES) -> DocumentVersion:
    return DocumentVersion.model_validate(
        {
            "rbac": "121",
            "amendment": 25,
            "resolution": "Resolução nº 801, de 04.05.2026",
            "issued_on": "2026-05-05",
            "source_url": "https://pergamum.example/RBAC121EMD25.pdf",
            "file_name": "rbac-121-em-25.pdf",
            "sha256": hashlib.sha256(content).hexdigest(),
        }
    )


def fake_client(served: bytes, requests: list[str]) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(str(request.url))
        return httpx.Response(200, content=served)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_missing_file_is_downloaded(tmp_path: Path) -> None:
    requests: list[str] = []

    downloaded = ensure_document(make_document(), fake_client(PDF_BYTES, requests), tmp_path)

    assert downloaded
    assert (tmp_path / "rbac-121-em-25.pdf").read_bytes() == PDF_BYTES
    assert requests == ["https://pergamum.example/RBAC121EMD25.pdf"]


def test_file_matching_the_checksum_is_not_downloaded_again(tmp_path: Path) -> None:
    (tmp_path / "rbac-121-em-25.pdf").write_bytes(PDF_BYTES)
    requests: list[str] = []

    downloaded = ensure_document(make_document(), fake_client(PDF_BYTES, requests), tmp_path)

    assert not downloaded
    assert requests == []


def test_unexpected_content_is_rejected_and_not_written(tmp_path: Path) -> None:
    client = fake_client(b"%PDF-1.7 a different file", [])

    with pytest.raises(ChecksumMismatchError):
        ensure_document(make_document(), client, tmp_path)

    assert list(tmp_path.iterdir()) == []
