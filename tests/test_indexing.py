import hashlib

import psycopg

from anac_rbacs.embeddings import HashingEmbedder, embed_provisions, to_vector_literal
from anac_rbacs.indexing import build_search_texts, load_document
from anac_rbacs.models import DocumentVersion, Provision


def make_provision(path: tuple[str, ...], text: str, section: str = "121.135") -> Provision:
    return Provision(
        rbac="121",
        amendment=25,
        subpart="G",
        section=section,
        section_title="Conteúdo do sistema de manuais",
        path=path,
        text=text,
        page=16,
    )


PROVISIONS = [
    make_provision(("a",), "Cada sistema de manuais requerido por RBAC 121.133 deve:"),
    make_provision(("a", "1"), "conter instruções e informações necessárias;"),
    make_provision(("a", "2"), "ter uma composição que facilite revisões;"),
]


def test_search_text_carries_heading_and_ancestors() -> None:
    assert build_search_texts(PROVISIONS)[2] == (
        "121.135 Conteúdo do sistema de manuais\n"
        "(a) Cada sistema de manuais requerido por RBAC 121.133 deve:\n"
        "(2) ter uma composição que facilite revisões;"
    )


def make_document() -> DocumentVersion:
    return DocumentVersion.model_validate(
        {
            "rbac": "121",
            "amendment": 999,  # a version no real document uses
            "resolution": "Resolução de teste",
            "issued_on": "2026-01-01",
            "source_url": "https://pergamum.example/test.pdf",
            "file_name": "test.pdf",
            "sha256": hashlib.sha256(b"test").hexdigest(),
        }
    )


def count_test_provisions(connection: psycopg.Connection) -> int:
    row = connection.execute(
        "SELECT count(*) FROM provisions p JOIN document_versions d ON d.id = p.document_id"
        " WHERE d.amendment = 999"
    ).fetchone()
    return row[0] if row else 0


def test_loading_twice_replaces_instead_of_duplicating(connection: psycopg.Connection) -> None:
    load_document(connection, make_document(), PROVISIONS)
    load_document(connection, make_document(), PROVISIONS)

    assert count_test_provisions(connection) == 3


def test_loaded_provisions_are_found_by_portuguese_search(connection: psycopg.Connection) -> None:
    load_document(connection, make_document(), PROVISIONS)

    rows = connection.execute(
        "SELECT p.citation FROM provisions p JOIN document_versions d ON d.id = p.document_id"
        " WHERE d.amendment = 999 AND p.tsv @@ websearch_to_tsquery('portuguese', %s)"
        " ORDER BY p.citation",
        ["composição revisões"],
    ).fetchall()

    assert rows == [("RBAC 121.135(a)(2)",)]


def test_nearest_neighbour_is_the_provision_sharing_the_most_words(
    connection: psycopg.Connection,
) -> None:
    load_document(connection, make_document(), PROVISIONS)
    ids = [
        row[0]
        for row in connection.execute(
            "SELECT p.id FROM provisions p JOIN document_versions d ON d.id = p.document_id"
            " WHERE d.amendment = 999"
        ).fetchall()
    ]
    embedder = HashingEmbedder()
    embed_provisions(connection, embedder, ids)

    # The HNSW index is approximate: with a WHERE filter it may return fewer rows than
    # LIMIT. An iterative scan keeps searching until the filter is satisfied.
    connection.execute("SET LOCAL hnsw.iterative_scan = strict_order")
    rows = connection.execute(
        "SELECT p.citation FROM provisions p JOIN document_versions d ON d.id = p.document_id"
        " WHERE d.amendment = 999 ORDER BY p.embedding <=> %s::vector LIMIT 1",
        [to_vector_literal(embedder.embed_query("composição que facilite revisões"))],
    ).fetchall()

    assert rows == [("RBAC 121.135(a)(2)",)]
