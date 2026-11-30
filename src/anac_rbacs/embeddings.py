"""Turn search texts into vectors, and store them in the provisions table."""

import argparse
import re
import time
import zlib
from collections.abc import Sequence
from typing import Protocol

import psycopg
from voyageai.client import Client as VoyageClient

from anac_rbacs.db import connect, migrate
from anac_rbacs.settings import Settings

BATCH_SIZE = 128
# Voyage accounts without a payment method get 3 requests and 10K tokens per minute.
SLOW_TOKENS_PER_MINUTE = 9_000  # below 10K, leaving room for the estimate being off
SLOW_MIN_PAUSE_SECONDS = 21.0  # under 3 requests per minute


class Embedder(Protocol):
    model: str

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class VoyageEmbedder:
    def __init__(self, api_key: str, model: str, dimensions: int) -> None:
        self.model = model
        self._dimensions = dimensions
        self._client = VoyageClient(api_key=api_key, max_retries=5)

    def _embed(self, texts: Sequence[str], input_type: str) -> list[list[float]]:
        result = self._client.embed(
            list(texts),
            model=self.model,
            input_type=input_type,
            output_dimension=self._dimensions,
        )
        return [[float(value) for value in vector] for vector in result.embeddings]

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return self._embed(texts, "document")

    def embed_query(self, text: str) -> list[float]:
        return self._embed([text], "query")[0]


class HashingEmbedder:
    """Deterministic bag-of-words vectors for tests: texts sharing words end up close."""

    model = "hashing-test"

    def __init__(self, dimensions: int = 1024) -> None:
        self._dimensions = dimensions

    def _vector(self, text: str) -> list[float]:
        vector = [0.0] * self._dimensions
        for word in re.findall(r"\w+", text.lower()):
            vector[zlib.crc32(word.encode()) % self._dimensions] += 1.0
        return vector

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._vector(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)


def to_vector_literal(vector: Sequence[float]) -> str:
    """pgvector's text format, sent with a ::vector cast: '[0.1,0.2,...]'."""
    return "[" + ",".join(repr(value) for value in vector) + "]"


def estimate_tokens(text: str) -> int:
    """A pessimistic token count: Portuguese runs closer to 4 characters per token."""
    return len(text) // 3 + 1


def slow_pause(tokens: int) -> float:
    """Seconds to wait after sending `tokens`, so both per-minute limits hold."""
    return max(SLOW_MIN_PAUSE_SECONDS, tokens / SLOW_TOKENS_PER_MINUTE * 60)


def within_budget(sizes: Sequence[tuple[int, int]], max_tokens: int | None) -> list[int]:
    """The ids of the longest prefix of (id, tokens) that fits `max_tokens`; never empty."""
    ids: list[int] = []
    total = 0
    for row_id, tokens in sizes:
        if ids and max_tokens is not None and total + tokens > max_tokens:
            break
        ids.append(row_id)
        total += tokens
    return ids


def pending_ids(
    connection: psycopg.Connection, model: str, limit: int, max_tokens: int | None = None
) -> list[int]:
    rows = connection.execute(
        "SELECT id, search_text FROM provisions"
        " WHERE embedding IS NULL OR embedding_model IS DISTINCT FROM %s"
        " ORDER BY id LIMIT %s",
        [model, limit],
    ).fetchall()
    return within_budget([(row_id, estimate_tokens(text)) for row_id, text in rows], max_tokens)


def embed_provisions(connection: psycopg.Connection, embedder: Embedder, ids: Sequence[int]) -> int:
    """Embed and store the given provisions; return the estimated tokens sent."""
    rows = connection.execute(
        "SELECT id, search_text FROM provisions WHERE id = ANY(%s) ORDER BY id", [list(ids)]
    ).fetchall()
    vectors = embedder.embed_documents([search_text for _id, search_text in rows])
    with connection.cursor() as cursor:
        cursor.executemany(
            "UPDATE provisions SET embedding = %s::vector, embedding_model = %s WHERE id = %s",
            [
                (to_vector_literal(vector), embedder.model, row_id)
                for (row_id, _text), vector in zip(rows, vectors, strict=True)
            ],
        )
    return sum(estimate_tokens(search_text) for _id, search_text in rows)


def voyage_embedder(settings: Settings) -> VoyageEmbedder:
    if settings.voyage_api_key is None:
        raise SystemExit("VOYAGE_API_KEY is not set (see .env.example)")
    return VoyageEmbedder(
        settings.voyage_api_key.get_secret_value(),
        settings.embedding_model,
        settings.embedding_dimensions,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--slow",
        action="store_true",
        help="stay within the rate limits of a Voyage account without a payment method",
    )
    args = parser.parse_args()
    max_tokens = SLOW_TOKENS_PER_MINUTE if args.slow else None

    settings = Settings()
    embedder = voyage_embedder(settings)
    with connect(settings) as connection:
        migrate(connection)
        done = 0
        while ids := pending_ids(connection, embedder.model, BATCH_SIZE, max_tokens):
            tokens = embed_provisions(connection, embedder, ids)
            connection.commit()  # each batch is saved: an interrupted run resumes here
            done += len(ids)
            print(f"embedded {done} provisions", flush=True)
            if args.slow:
                time.sleep(slow_pause(tokens))


if __name__ == "__main__":
    main()
