import psycopg

from anac_rbacs.embeddings import HashingEmbedder, embed_provisions, to_vector_literal
from anac_rbacs.indexing import load_document
from anac_rbacs.search import (
    current_document_ids,
    lexical_ranking,
    reciprocal_rank_fusion,
    search,
    semantic_ranking,
    without_stopwords,
)
from tests.test_indexing import PROVISIONS, make_document


def test_an_id_found_by_both_legs_beats_ids_found_by_one() -> None:
    fused = reciprocal_rank_fusion([[1, 2, 3], [4, 2, 5]])

    assert fused[0][0] == 2


def test_score_is_the_sum_of_reciprocal_ranks() -> None:
    fused = dict(reciprocal_rank_fusion([[7], [8, 7]], k=60))

    assert fused[7] == 1 / 61 + 1 / 62
    assert fused[8] == 1 / 61


def test_ties_are_broken_by_id_so_results_are_stable() -> None:
    fused = reciprocal_rank_fusion([[9], [3]])

    assert [row_id for row_id, _score in fused] == [3, 9]


def test_empty_rankings_give_no_results() -> None:
    assert reciprocal_rank_fusion([[], []]) == []


def test_latest_amendment_is_searched_unless_one_is_asked_for(
    connection: psycopg.Connection,
) -> None:
    load_document(connection, make_document().model_copy(update={"amendment": 998}), PROVISIONS)
    load_document(connection, make_document(), PROVISIONS)  # amendment 999

    [latest] = current_document_ids(connection, rbac="121")
    [older] = current_document_ids(connection, rbac="121", amendment=998)

    assert latest != older
    amendment = connection.execute(
        "SELECT amendment FROM document_versions WHERE id = %s", [latest]
    ).fetchone()
    assert amendment == (999,)


def test_lexical_search_matches_any_word(connection: psycopg.Connection) -> None:
    load_document(connection, make_document(), PROVISIONS)
    [document] = current_document_ids(connection, rbac="121")

    # No provision has both words: with AND this would find nothing.
    ids = lexical_ranking(connection, "revisões instruções", [document])

    assert len(ids) == 2


def embed_test_document(connection: psycopg.Connection) -> int:
    """Load the sample document with hashing embeddings; return its id."""
    load_document(connection, make_document(), PROVISIONS)
    [document] = current_document_ids(connection, rbac="121")
    ids = [
        row[0]
        for row in connection.execute(
            "SELECT id FROM provisions WHERE document_id = %s", [document]
        ).fetchall()
    ]
    embed_provisions(connection, HashingEmbedder(), ids)
    return document


def test_semantic_search_ranks_the_closest_provision_first(
    connection: psycopg.Connection,
) -> None:
    document = embed_test_document(connection)
    embedder = HashingEmbedder()

    ids = semantic_ranking(
        connection,
        embedder.embed_query("composição que facilite revisões"),
        [document],
        model=embedder.model,
    )

    citation = connection.execute("SELECT citation FROM provisions WHERE id = %s", [ids[0]])
    assert citation.fetchone() == ("RBAC 121.135(a)(2)",)


def test_semantic_search_ignores_vectors_from_another_model(
    connection: psycopg.Connection,
) -> None:
    document = embed_test_document(connection)

    ids = semantic_ranking(
        connection, HashingEmbedder().embed_query("revisões"), [document], model="voyage-4"
    )

    assert ids == []


def test_search_returns_citations_with_the_rank_from_each_leg(
    connection: psycopg.Connection,
) -> None:
    embed_test_document(connection)

    hits = search(
        connection,
        HashingEmbedder(),
        "composição que facilite revisões",
        rbac="121",
        strategy="hybrid",
    )

    assert hits[0].citation == "RBAC 121.135(a)(2)"
    assert hits[0].lexical_rank is not None
    assert hits[0].semantic_rank is not None


def test_search_in_an_unknown_rbac_finds_nothing(connection: psycopg.Connection) -> None:
    assert search(connection, HashingEmbedder(), "manual", rbac="999") == []


def test_stopwords_are_dropped_from_the_question_in_any_case() -> None:
    assert without_stopwords("Como DEVE ser organizado o sistema de manuais?") == (
        "Como organizado o sistema de manuais"
    )


def test_a_question_made_only_of_stopwords_finds_nothing_by_text(
    connection: psycopg.Connection,
) -> None:
    load_document(connection, make_document(), PROVISIONS)
    [document] = current_document_ids(connection, rbac="121")

    assert lexical_ranking(connection, "deve ser", [document]) == []


class FailingEmbedder(HashingEmbedder):
    def embed_query(self, text: str) -> list[float]:
        raise AssertionError("lexical search must not embed the question")


def test_semantic_is_the_default_and_skips_the_lexical_leg(connection: psycopg.Connection) -> None:
    embed_test_document(connection)

    hits = search(connection, HashingEmbedder(), "composição que facilite revisões", rbac="121")

    assert hits[0].citation == "RBAC 121.135(a)(2)"
    assert all(hit.lexical_rank is None for hit in hits)


def test_lexical_strategy_never_calls_the_embedder(connection: psycopg.Connection) -> None:
    embed_test_document(connection)

    hits = search(connection, FailingEmbedder(), "revisões", rbac="121", strategy="lexical")

    assert [hit.citation for hit in hits] == ["RBAC 121.135(a)(2)"]


def test_no_approximate_vector_index_exists(connection: psycopg.Connection) -> None:
    # Semantic search must be exact: an HNSW or IVFFlat index lets the planner trade recall
    # for speed, which cost the eval an answer in production (see migration 004).
    approximate = connection.execute(
        "SELECT indexname FROM pg_indexes WHERE tablename = 'provisions'"
        " AND (indexdef ILIKE '%%USING hnsw%%' OR indexdef ILIKE '%%USING ivfflat%%')"
    ).fetchall()

    assert approximate == []


def test_semantic_ranking_matches_a_brute_force_ranking(connection: psycopg.Connection) -> None:
    document = embed_test_document(connection)
    query = HashingEmbedder().embed_query("revisões do manual")
    rows = connection.execute(
        "SELECT id, embedding <=> %s::vector FROM provisions WHERE document_id = %s",
        [to_vector_literal(query), document],
    ).fetchall()
    expected = [row_id for row_id, _ in sorted(rows, key=lambda row: (row[1], row[0]))]

    ranked = semantic_ranking(connection, query, [document], HashingEmbedder().model)

    assert ranked == expected[: len(ranked)]
