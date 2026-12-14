"""Export provision embeddings to a file and load them into another database.

Vectors are matched by document and citation, not by row id, and carry a hash of the text
they were computed from: a vector whose provision text has since changed is skipped, so
re-running the embeddings script fills in only what changed.
"""

import argparse
import gzip
import hashlib
import json
from collections.abc import Iterable, Iterator
from pathlib import Path

import psycopg
from pydantic import BaseModel

from anac_rbacs.db import connect
from anac_rbacs.embeddings import to_vector_literal

DEFAULT_SNAPSHOT = Path("data/embeddings.jsonl.gz")


class EmbeddingRecord(BaseModel):
    rbac: str
    amendment: int
    citation: str
    text_sha256: str
    model: str
    embedding: list[float]


def text_digest(search_text: str) -> str:
    return hashlib.sha256(search_text.encode()).hexdigest()


def export_embeddings(connection: psycopg.Connection, path: Path) -> int:
    rows = connection.execute(
        "SELECT d.rbac, d.amendment, p.citation, p.search_text, p.embedding_model,"
        " p.embedding::text"
        " FROM provisions p JOIN document_versions d ON d.id = p.document_id"
        " WHERE p.embedding IS NOT NULL"
        " ORDER BY d.rbac, d.amendment, p.id"
    ).fetchall()
    with gzip.open(path, "wt", encoding="utf-8") as file:
        for rbac, amendment, citation, search_text, model, embedding in rows:
            record = EmbeddingRecord(
                rbac=rbac,
                amendment=amendment,
                citation=citation,
                text_sha256=text_digest(search_text),
                model=model,
                # pgvector prints a vector as "[0.1,0.2,...]", which is also a JSON array.
                embedding=json.loads(embedding),
            )
            file.write(record.model_dump_json() + "\n")
    return len(rows)


def read_snapshot(path: Path) -> Iterator[EmbeddingRecord]:
    with gzip.open(path, "rt", encoding="utf-8") as file:
        for line in file:
            yield EmbeddingRecord.model_validate_json(line)


def import_embeddings(
    connection: psycopg.Connection, records: Iterable[EmbeddingRecord]
) -> tuple[int, int]:
    """Returns how many vectors were loaded and how many were skipped as stale."""
    current = {
        (rbac, amendment, citation): (row_id, text_digest(search_text))
        for row_id, rbac, amendment, citation, search_text in connection.execute(
            "SELECT p.id, d.rbac, d.amendment, p.citation, p.search_text"
            " FROM provisions p JOIN document_versions d ON d.id = p.document_id"
        )
    }
    updates = []
    skipped = 0
    for record in records:
        match = current.get((record.rbac, record.amendment, record.citation))
        if match is None or match[1] != record.text_sha256:
            skipped += 1  # provision gone, or its text changed since it was embedded
            continue
        updates.append((to_vector_literal(record.embedding), record.model, match[0]))

    # executemany pipelines the updates instead of waiting for each one: it matters on a
    # remote database, where every round trip costs tens of milliseconds.
    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            "UPDATE provisions SET embedding = %s::vector, embedding_model = %s WHERE id = %s",
            updates,
        )
    return len(updates), skipped


def missing_vectors(connection: psycopg.Connection) -> int:
    row = connection.execute("SELECT count(*) FROM provisions WHERE embedding IS NULL").fetchone()
    return row[0] if row else 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Export or import provision embeddings.")
    parser.add_argument("action", choices=["export", "import"])
    parser.add_argument("--path", type=Path, default=DEFAULT_SNAPSHOT)
    parser.add_argument(
        "--strict",
        action="store_true",
        help="import: fail if any provision is left without a vector (the snapshot is stale)",
    )
    args = parser.parse_args()

    with connect() as connection:
        if args.action == "export":
            count = export_embeddings(connection, args.path)
            print(f"exported {count} vectors to {args.path}")
        else:
            loaded, skipped = import_embeddings(connection, read_snapshot(args.path))
            print(f"loaded {loaded} vectors, skipped {skipped} stale ones")
            missing = missing_vectors(connection)
            if args.strict and missing:
                raise SystemExit(
                    f"{missing} provisions have no vector: the snapshot predates the current"
                    " corpus; run the embeddings script, then export and publish a new snapshot"
                )


if __name__ == "__main__":
    main()
