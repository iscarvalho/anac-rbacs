from anac_rbacs.embeddings import (
    Embedder,
    HashingEmbedder,
    slow_pause,
    to_vector_literal,
    within_budget,
)
from anac_rbacs.settings import Settings


def test_hashing_embedder_is_deterministic_and_has_the_schema_dimension() -> None:
    embedder: Embedder = HashingEmbedder()  # also checks it satisfies the protocol

    first, second = embedder.embed_documents(["revisão do manual", "revisão do manual"])

    assert first == second == embedder.embed_query("revisão do manual")
    assert len(first) == Settings().embedding_dimensions


def test_vector_literal_is_pgvector_text_format() -> None:
    assert to_vector_literal([0.5, -1.0, 2.25]) == "[0.5,-1.0,2.25]"


def test_api_key_never_appears_when_settings_are_printed() -> None:
    settings = Settings.model_validate({"VOYAGE_API_KEY": "pa-not-a-real-key"})

    assert "pa-not-a-real-key" not in repr(settings)
    assert settings.voyage_api_key is not None
    assert settings.voyage_api_key.get_secret_value() == "pa-not-a-real-key"


def test_batches_stop_before_the_token_budget_but_never_come_out_empty() -> None:
    sizes = [(1, 3_000), (2, 3_000), (3, 3_000), (4, 10)]

    assert within_budget(sizes, 8_000) == [1, 2]
    assert within_budget([(5, 20_000), (6, 10)], 8_000) == [5]  # too big alone: sent anyway
    assert within_budget(sizes, None) == [1, 2, 3, 4]


def test_slow_pause_keeps_both_per_minute_limits() -> None:
    assert slow_pause(100) == 21.0  # small batches: the 3 requests per minute limit
    assert slow_pause(9_000) == 60.0  # a full budget: wait the whole minute
