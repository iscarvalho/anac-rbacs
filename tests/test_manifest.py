import hashlib
from pathlib import Path

import pytest
from pydantic import ValidationError

from anac_rbacs.manifest import load_manifest
from anac_rbacs.models import DocumentVersion

RAW_DIR = Path("data/raw")


def test_manifest_lists_every_corpus_document() -> None:
    manifest = load_manifest()

    assert {(doc.rbac, doc.amendment) for doc in manifest.documents} == {
        ("121", 24),
        ("121", 25),
        ("135", 15),
    }


def test_rbac_number_must_be_a_string() -> None:
    with pytest.raises(ValidationError) as exc_info:
        DocumentVersion.model_validate(
            {
                "rbac": 121,  # what an unquoted YAML value becomes
                "amendment": 25,
                "resolution": "Resolução nº 801, de 04.05.2026",
                "issued_on": "2026-05-05",
                "source_url": "https://pergamum.anac.gov.br/pergamum/vinculos/RBAC121EMD25.pdf",
                "file_name": "rbac-121-em-25.pdf",
                "sha256": "0" * 64,
            }
        )
    assert [error["loc"] for error in exc_info.value.errors()] == [("rbac",)]


@pytest.mark.parametrize("document", load_manifest().documents, ids=lambda doc: doc.file_name)
def test_local_file_matches_manifest_checksum(document: DocumentVersion) -> None:
    path = RAW_DIR / document.file_name
    if not path.exists():
        pytest.skip("raw PDFs are not versioned")

    assert hashlib.sha256(path.read_bytes()).hexdigest() == document.sha256
