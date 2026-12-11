"""Retrieval evaluation: questions with the citations that answer them."""

import argparse
import json
import time
from collections.abc import Sequence
from pathlib import Path

import psycopg
import yaml
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator

from anac_rbacs.db import connect
from anac_rbacs.embeddings import Embedder, voyage_embedder
from anac_rbacs.reading import CitationRef, is_within, parse_citation
from anac_rbacs.search import (
    DEFAULT_STRATEGY,
    current_document_ids,
    lexical_ranking,
    reciprocal_rank_fusion,
    semantic_ranking,
)
from anac_rbacs.settings import Settings

DEFAULT_CASES = Path("evals/retrieval.yaml")


class RetrievalCase(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    question: str
    rbac: str | None = None  # search only this RBAC, as an agent would after reading the question
    expected: list[str] = Field(min_length=1)  # citations; a hit within any of them counts
    note: str | None = None

    @field_validator("expected")
    @classmethod
    def _citations_parse(cls, expected: list[str]) -> list[str]:
        for citation in expected:
            parse_citation(citation)  # raises ValueError, which Pydantic reports with the case
        return expected

    tags: list[str] = []  # e.g. "paraphrase", "exact-term": metrics are also reported per tag


def load_cases(path: Path = DEFAULT_CASES) -> list[RetrievalCase]:
    cases = TypeAdapter(list[RetrievalCase]).validate_python(
        yaml.safe_load(path.read_text(encoding="utf-8"))
    )
    ids = [case.id for case in cases]
    duplicates = sorted({case_id for case_id in ids if ids.count(case_id) > 1})
    if duplicates:
        raise ValueError(f"duplicate case ids: {duplicates}")
    return cases


def covers(expected: CitationRef, hit: CitationRef) -> bool:
    """True if `hit` is the expected provision or lies within it (a section covers its items)."""
    return (
        expected.rbac == hit.rbac
        and expected.section == hit.section
        and is_within(hit.path, expected.path)
    )


def first_hit_rank(hits: Sequence[str], expected: Sequence[str]) -> int | None:
    """1-based rank of the first hit covered by any expected citation, or None."""
    expected_refs = [parse_citation(citation) for citation in expected]
    for rank, citation in enumerate(hits, start=1):
        hit = parse_citation(citation)
        if any(covers(ref, hit) for ref in expected_refs):
            return rank
    return None


CUTOFFS = (1, 3, 10)


def summarize(ranks: Sequence[int | None]) -> dict[str, float]:
    """Mean hit@k for each cutoff and the mean reciprocal rank, over all questions."""
    if not ranks:
        raise ValueError("no ranks to summarize")
    metrics = {
        f"hit@{k}": sum(rank is not None and rank <= k for rank in ranks) / len(ranks)
        for k in CUTOFFS
    }
    metrics["mrr"] = sum(1 / rank for rank in ranks if rank is not None) / len(ranks)
    return metrics


DEFAULT_VECTORS = Path("evals/query_vectors.json")


class CachingEmbedder:
    """Wraps an embedder, keeping question vectors in a JSON file so evals run offline.

    Uncached questions are embedded at most once every `min_interval` seconds, to stay
    within the rate limits of a Voyage account without a payment method.
    """

    def __init__(self, embedder: Embedder, path: Path, min_interval: float = 0.0) -> None:
        self.model = embedder.model
        self._embedder = embedder
        self._path = path
        self._min_interval = min_interval
        self._last_call = float("-inf")
        self._cache: dict[str, dict[str, list[float]]] = (
            json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        )

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return self._embedder.embed_documents(texts)  # only questions are cached

    def embed_query(self, text: str) -> list[float]:
        vectors = self._cache.setdefault(self.model, {})
        if text not in vectors:
            wait = self._last_call + self._min_interval - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            vectors[text] = self._embedder.embed_query(text)
            self._last_call = time.monotonic()
            self._path.write_text(json.dumps(self._cache, sort_keys=True), encoding="utf-8")
        return vectors[text]


class OfflineEmbedder:
    """Stands in for the API where only cached question vectors may be used, as in CI."""

    def __init__(self, model: str) -> None:
        self.model = model

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        raise RuntimeError("offline: documents cannot be embedded")

    def embed_query(self, text: str) -> list[float]:
        raise RuntimeError(
            f"offline: {text!r} is not in {DEFAULT_VECTORS}; run the eval once without"
            " --offline to embed it, then commit the file"
        )


STRATEGIES = ("lexical", "semantic", "hybrid")


def rank_case(
    connection: psycopg.Connection, embedder: Embedder, case: RetrievalCase
) -> dict[str, int | None]:
    """Where each strategy ranks the first expected citation, within its top 10."""
    documents = current_document_ids(connection, case.rbac)
    lexical = lexical_ranking(connection, case.question, documents)
    semantic = semantic_ranking(
        connection, embedder.embed_query(case.question), documents, embedder.model
    )
    hybrid = [row_id for row_id, _score in reciprocal_rank_fusion([lexical, semantic])]

    top = max(CUTOFFS)
    rankings = {"lexical": lexical[:top], "semantic": semantic[:top], "hybrid": hybrid[:top]}
    ids = [row_id for ranking in rankings.values() for row_id in ranking]
    citations: dict[int, str] = dict(
        connection.execute(
            "SELECT id, citation FROM provisions WHERE id = ANY(%s)", [ids]
        ).fetchall()
    )
    return {
        strategy: first_hit_rank([citations[row_id] for row_id in ranking], case.expected)
        for strategy, ranking in rankings.items()
    }


def _show(rank: int | None) -> str:
    return "-" if rank is None else str(rank)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the retrieval eval.")
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument(
        "--offline", action="store_true", help="use cached question vectors only (no API key)"
    )
    parser.add_argument(
        "--min-mrr", type=float, help="fail if the default strategy's MRR is below this"
    )
    args = parser.parse_args()

    cases = load_cases(args.cases)
    settings = Settings()
    inner: Embedder = (
        OfflineEmbedder(settings.embedding_model) if args.offline else voyage_embedder(settings)
    )
    embedder = CachingEmbedder(inner, DEFAULT_VECTORS, min_interval=21.0)

    with connect(settings) as connection:
        ranks = {case.id: rank_case(connection, embedder, case) for case in cases}

    print(f"{'case':<32}" + "".join(f"{strategy:>10}" for strategy in STRATEGIES))
    for case_id, by_strategy in ranks.items():
        print(f"{case_id:<32}" + "".join(f"{_show(by_strategy[s]):>10}" for s in STRATEGIES))

    print()
    summaries = {
        s: summarize([by_strategy[s] for by_strategy in ranks.values()]) for s in STRATEGIES
    }
    metrics = list(summaries["hybrid"])
    print(f"{'strategy':<12}" + "".join(f"{metric:>10}" for metric in metrics))
    for strategy, summary in summaries.items():
        print(f"{strategy:<12}" + "".join(f"{summary[metric]:>10.2f}" for metric in metrics))

    for tag in sorted({tag for case in cases for tag in case.tags}):
        tagged = [case.id for case in cases if tag in case.tags]
        print(f"\n{tag} ({len(tagged)} cases)")
        for strategy in STRATEGIES:
            summary = summarize([ranks[case_id][strategy] for case_id in tagged])
            print(f"{strategy:<12}" + "".join(f"{summary[m]:>10.2f}" for m in metrics))

    mrr = summaries[DEFAULT_STRATEGY]["mrr"]
    if args.min_mrr is not None and mrr < args.min_mrr:
        raise SystemExit(f"MRR of {DEFAULT_STRATEGY} search is {mrr:.2f}, below {args.min_mrr:.2f}")


if __name__ == "__main__":
    main()
