"""Hybrid search: full-text and vector rankings merged by reciprocal rank fusion."""

import argparse
import re
from collections import defaultdict
from collections.abc import Sequence
from typing import Literal, get_args

import psycopg
from pydantic import BaseModel, ConfigDict

from anac_rbacs.db import connect
from anac_rbacs.embeddings import Embedder, to_vector_literal, voyage_embedder
from anac_rbacs.settings import Settings

RRF_K = 60


def reciprocal_rank_fusion(
    rankings: Sequence[Sequence[int]], k: int = RRF_K
) -> list[tuple[int, float]]:
    """Merge ranked id lists into one, best first, as (id, score) pairs.

    Each list adds 1 / (k + rank) to the ids it contains, with rank starting at 1.
    """
    scores: defaultdict[int, float] = defaultdict(float)
    for ranking in rankings:
        for rank, row_id in enumerate(ranking, start=1):
            scores[row_id] += 1 / (k + rank)
    return sorted(scores.items(), key=lambda item: (-item[1], item[0]))


def current_document_ids(
    connection: psycopg.Connection, rbac: str | None = None, amendment: int | None = None
) -> list[int]:
    """Documents to search: the latest amendment of each RBAC, unless one is asked for."""
    rows = connection.execute(
        "SELECT DISTINCT ON (rbac) id FROM document_versions"
        " WHERE (%(rbac)s::text IS NULL OR rbac = %(rbac)s)"
        " AND (%(amendment)s::int IS NULL OR amendment = %(amendment)s)"
        " ORDER BY rbac, amendment DESC",
        {"rbac": rbac, "amendment": amendment},
    ).fetchall()
    return [row[0] for row in rows]


# Words too common in the regulations to tell provisions apart ("deve" is in 58% of RBAC 121),
# which Postgres's Portuguese dictionary keeps. Question words go too.
STOPWORDS = frozenset(
    {
        "deve",
        "devem",
        "deverá",
        "deverão",
        "deveria",
        "ser",
        "sido",
        "sendo",
        "será",
        "serão",
        "ter",
        "tem",
        "têm",
        "pode",
        "podem",
        "poderá",
        "qual",
        "quais",
        "quando",
        "onde",
        "quem",
        "preciso",
        "precisa",
        "necessário",
    }
)
WORD = re.compile(r"\w+")


def without_stopwords(query: str) -> str:
    """Drop the words in STOPWORDS from a question, keeping the others in order."""
    return " ".join(word for word in WORD.findall(query) if word.lower() not in STOPWORDS)


def lexical_ranking(
    connection: psycopg.Connection, query: str, document_ids: Sequence[int], limit: int = 50
) -> list[int]:
    """Provision ids matching any word of `query`, best first."""
    rows = connection.execute(
        "WITH q AS ("
        "  SELECT replace(plainto_tsquery('portuguese', %(query)s)::text, ' & ', ' | ')::tsquery"
        "  AS tsq"
        ")"
        " SELECT p.id FROM provisions p, q"
        " WHERE p.document_id = ANY(%(documents)s) AND p.tsv @@ q.tsq"
        " ORDER BY ts_rank_cd(p.tsv, q.tsq) DESC, p.id"
        " LIMIT %(limit)s",
        {"query": without_stopwords(query), "documents": list(document_ids), "limit": limit},
    ).fetchall()
    return [row[0] for row in rows]


def semantic_ranking(
    connection: psycopg.Connection,
    query_vector: Sequence[float],
    document_ids: Sequence[int],
    model: str,
    limit: int = 50,
) -> list[int]:
    """Provision ids closest in meaning to `query_vector`, best first."""
    with connection.transaction():
        # HNSW applies the WHERE filter after its approximate search, so a selective filter
        # could return fewer than `limit` rows; an iterative scan keeps searching.
        connection.execute("SET LOCAL hnsw.iterative_scan = strict_order")
        rows = connection.execute(
            "SELECT id FROM provisions"
            " WHERE document_id = ANY(%(documents)s) AND embedding_model = %(model)s"
            " ORDER BY embedding <=> %(vector)s::vector"
            " LIMIT %(limit)s",
            {
                "documents": list(document_ids),
                "model": model,
                "vector": to_vector_literal(query_vector),
                "limit": limit,
            },
        ).fetchall()
    return [row[0] for row in rows]


Strategy = Literal["semantic", "hybrid", "lexical"]
# The retrieval eval (evals/retrieval.yaml, 23 questions) ranked semantic search best: MRR 0.94
# against 0.88 for hybrid; weighting the lexical leg in the fusion did not beat it.
DEFAULT_STRATEGY: Strategy = "semantic"


class SearchHit(BaseModel):
    """One provision found by `search`, with how each leg ranked it."""

    model_config = ConfigDict(frozen=True)

    citation: str  # "RBAC 121.135(a)(2)"
    rbac: str
    amendment: int
    section_title: str
    text: str
    page: int
    score: float
    lexical_rank: int | None  # None: not found by full-text search
    semantic_rank: int | None  # None: not among the nearest vectors


def search(
    connection: psycopg.Connection,
    embedder: Embedder,
    query: str,
    *,
    rbac: str | None = None,
    amendment: int | None = None,
    strategy: Strategy = DEFAULT_STRATEGY,
    limit: int = 10,
) -> list[SearchHit]:
    """Find the provisions that best answer `query`, best first."""
    documents = current_document_ids(connection, rbac, amendment)
    if not documents:
        return []
    # A strategy that leaves a leg out passes an empty ranking: fusing a single ranking keeps
    # its order, and the skipped leg costs nothing (no query, or no embedding call).
    lexical = lexical_ranking(connection, query, documents) if strategy != "semantic" else []
    semantic = (
        semantic_ranking(connection, embedder.embed_query(query), documents, embedder.model)
        if strategy != "lexical"
        else []
    )
    fused = reciprocal_rank_fusion([lexical, semantic])[:limit]

    rows = connection.execute(
        "SELECT p.id, p.citation, d.rbac, d.amendment, p.section_title, p.text, p.page"
        " FROM provisions p JOIN document_versions d ON d.id = p.document_id"
        " WHERE p.id = ANY(%s)",
        [[row_id for row_id, _score in fused]],
    ).fetchall()
    by_id = {row[0]: row for row in rows}
    lexical_ranks = {row_id: rank for rank, row_id in enumerate(lexical, start=1)}
    semantic_ranks = {row_id: rank for rank, row_id in enumerate(semantic, start=1)}

    hits = []
    for row_id, score in fused:
        _id, citation, hit_rbac, hit_amendment, section_title, text, page = by_id[row_id]
        hits.append(
            SearchHit(
                citation=citation,
                rbac=hit_rbac,
                amendment=hit_amendment,
                section_title=section_title,
                text=text,
                page=page,
                score=score,
                lexical_rank=lexical_ranks.get(row_id),
                semantic_rank=semantic_ranks.get(row_id),
            )
        )
    return hits


def main() -> None:
    parser = argparse.ArgumentParser(description="Search the RBAC provisions.")
    parser.add_argument("query")
    parser.add_argument("--rbac")
    parser.add_argument("--amendment", type=int)
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--strategy", choices=get_args(Strategy), default=DEFAULT_STRATEGY)
    args = parser.parse_args()

    settings = Settings()
    with connect(settings) as connection:
        hits = search(
            connection,
            voyage_embedder(settings),
            args.query,
            rbac=args.rbac,
            amendment=args.amendment,
            strategy=args.strategy,
            limit=args.limit,
        )
    for hit in hits:
        ranks = f"lexical={hit.lexical_rank} semantic={hit.semantic_rank}"
        print(f"{hit.score:.4f}  {hit.citation}  ({ranks})")
        print(f"        {hit.text[:120]}")


if __name__ == "__main__":
    main()
