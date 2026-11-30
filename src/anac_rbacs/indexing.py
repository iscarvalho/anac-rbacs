"""Load processed provisions into Postgres, with the context used for search."""

from collections.abc import Sequence

import psycopg
from psycopg.types.json import Jsonb

from anac_rbacs.db import connect, migrate
from anac_rbacs.ingest import processed_path, read_provisions
from anac_rbacs.manifest import load_manifest
from anac_rbacs.models import DocumentVersion, Provision

# Ancestors only give context; a long one (e.g. a definitions preamble) is cut short.
MAX_ANCESTOR_CHARS = 300


def _label(provision: Provision) -> str:
    return f"({provision.path[-1]}) " if provision.path else ""


def build_search_texts(provisions: Sequence[Provision]) -> list[str]:
    """For each provision: section heading, then ancestor paragraphs, then its own text."""
    by_key = {(p.section, p.path): p for p in provisions}
    search_texts = []
    for provision in provisions:
        parts = [f"{provision.section} {provision.section_title}"]
        for depth in range(len(provision.path)):
            ancestor = by_key.get((provision.section, provision.path[:depth]))
            if ancestor is not None and ancestor.text:
                parts.append(_label(ancestor) + ancestor.text[:MAX_ANCESTOR_CHARS])
        parts.append(_label(provision) + provision.text)
        search_texts.append("\n".join(parts))
    return search_texts


def load_document(
    connection: psycopg.Connection, document: DocumentVersion, provisions: Sequence[Provision]
) -> None:
    """Replace one amendment in the database: delete it (cascading) and insert it again."""
    with connection.transaction():
        connection.execute(
            "DELETE FROM document_versions WHERE rbac = %s AND amendment = %s",
            [document.rbac, document.amendment],
        )
        row = connection.execute(
            "INSERT INTO document_versions"
            " (rbac, amendment, resolution, issued_on, effective_date, source_url, sha256)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id",
            [
                document.rbac,
                document.amendment,
                document.resolution,
                document.issued_on,
                document.effective_date,
                str(document.source_url),
                document.sha256,
            ],
        ).fetchone()
        if row is None:
            raise RuntimeError("INSERT ... RETURNING returned no row")
        document_id = row[0]

        with connection.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO provisions (document_id, citation, subpart, section, section_title,"
                " path, text, amended_by, page, search_text)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                [
                    (
                        document_id,
                        provision.citation,
                        provision.subpart,
                        provision.section,
                        provision.section_title,
                        list(provision.path),
                        provision.text,
                        Jsonb([note.model_dump(mode="json") for note in provision.amended_by]),
                        provision.page,
                        search_text,
                    )
                    for provision, search_text in zip(
                        provisions, build_search_texts(provisions), strict=True
                    )
                ],
            )


def main() -> None:
    with connect() as connection:
        migrate(connection)
        for document in load_manifest().documents:
            provisions = read_provisions(processed_path(document))
            load_document(connection, document, provisions)
            print(f"RBAC {document.rbac} EMD {document.amendment}: {len(provisions)} provisions")


if __name__ == "__main__":
    main()
