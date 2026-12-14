from pathlib import Path

import psycopg
import pytest

from anac_rbacs.snapshot import (
    export_embeddings,
    import_embeddings,
    missing_vectors,
    read_snapshot,
)
from tests.test_search import embed_test_document


@pytest.fixture
def only_test_document(connection: psycopg.Connection) -> psycopg.Connection:
    """The test document alone: the real corpus is deleted, inside the rolled-back transaction.

    A snapshot covers the whole database, so with the real corpus loaded these tests would
    export thousands of vectors, and citations would repeat across amendments.
    """
    connection.execute("DELETE FROM document_versions")
    embed_test_document(connection)
    return connection


def vectors(connection: psycopg.Connection) -> dict[str, str | None]:
    rows = connection.execute("SELECT citation, embedding::text FROM provisions").fetchall()
    return dict(rows)


def clear_vectors(connection: psycopg.Connection) -> None:
    connection.execute("UPDATE provisions SET embedding = NULL, embedding_model = NULL")


def test_a_snapshot_restores_every_vector(
    only_test_document: psycopg.Connection, tmp_path: Path
) -> None:
    connection = only_test_document
    before = vectors(connection)
    path = tmp_path / "embeddings.jsonl.gz"

    exported = export_embeddings(connection, path)
    clear_vectors(connection)
    loaded, skipped = import_embeddings(connection, read_snapshot(path))

    assert (exported, loaded, skipped) == (len(before), len(before), 0)
    assert vectors(connection) == before
    assert missing_vectors(connection) == 0


def test_a_vector_is_skipped_when_its_text_changed(
    only_test_document: psycopg.Connection, tmp_path: Path
) -> None:
    connection = only_test_document
    path = tmp_path / "embeddings.jsonl.gz"
    export_embeddings(connection, path)
    clear_vectors(connection)
    connection.execute(
        "UPDATE provisions SET search_text = search_text || ' (revised)'"
        " WHERE citation = 'RBAC 121.135(a)(2)'"
    )

    loaded, skipped = import_embeddings(connection, read_snapshot(path))

    assert skipped == 1
    assert vectors(connection)["RBAC 121.135(a)(2)"] is None
    assert missing_vectors(connection) == 1
    assert loaded == len(vectors(connection)) - 1
