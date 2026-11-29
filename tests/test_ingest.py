from pathlib import Path

import pytest

from anac_rbacs.download import RAW_DIR
from anac_rbacs.ingest import parse_document, processed_path, read_provisions, write_provisions
from anac_rbacs.manifest import load_manifest
from anac_rbacs.models import AmendmentAction, AmendmentNote, DocumentVersion, NoteScope, Provision


def test_provisions_survive_a_round_trip_through_jsonl(tmp_path: Path) -> None:
    provision = Provision(
        rbac="121",
        amendment=25,
        subpart="G",
        section="121.135",
        section_title="Conteúdo do sistema de manuais",
        path=("a", "2"),
        text="ter uma composição que facilite revisões;",
        amended_by=(
            AmendmentNote(
                action=AmendmentAction.AMENDED,
                scope=NoteScope.PROVISION,
                resolution="Resolução nº 526, de 06.08.2019",
            ),
        ),
        page=16,
    )
    path = tmp_path / "out.jsonl"

    write_provisions([provision], path)

    assert read_provisions(path) == [provision]
    assert "composição" in path.read_text(encoding="utf-8")  # UTF-8, not \u escapes


@pytest.mark.parametrize("document", load_manifest().documents, ids=lambda doc: doc.file_name)
def test_every_manifest_document_has_a_processed_file(document: DocumentVersion) -> None:
    assert len(read_provisions(processed_path(document))) > 2000


@pytest.mark.corpus
@pytest.mark.parametrize("document", load_manifest().documents, ids=lambda doc: doc.file_name)
def test_processed_file_is_up_to_date_with_the_parser(document: DocumentVersion) -> None:
    if not (RAW_DIR / document.file_name).exists():
        pytest.skip("raw PDFs are not versioned")

    assert read_provisions(processed_path(document)) == parse_document(document).provisions
