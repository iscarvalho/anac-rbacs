from pathlib import Path

import psycopg
import pytest
from pydantic import ValidationError

from anac_rbacs.embeddings import HashingEmbedder
from anac_rbacs.evals import (
    CachingEmbedder,
    OfflineEmbedder,
    RetrievalCase,
    covers,
    first_hit_rank,
    load_cases,
    rank_case,
    summarize,
)
from anac_rbacs.reading import parse_citation
from tests.test_search import embed_test_document


def test_the_committed_cases_load() -> None:
    cases = load_cases()

    assert len(cases) >= 7
    assert all(case.expected for case in cases)


def write_cases(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "cases.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_a_misspelled_citation_is_rejected_when_loading(tmp_path: Path) -> None:
    path = write_cases(tmp_path, '- {id: a, question: q, expected: ["RBAC121-135"]}\n')

    with pytest.raises(ValidationError, match="not a citation"):
        load_cases(path)


def test_duplicate_ids_are_rejected(tmp_path: Path) -> None:
    case = '- {id: a, question: q, expected: ["RBAC 121.135"]}\n'
    path = write_cases(tmp_path, case * 2)

    with pytest.raises(ValueError, match="duplicate case ids"):
        load_cases(path)


@pytest.mark.parametrize(
    ("expected", "hit", "covered"),
    [
        ("RBAC 121.135", "RBAC 121.135(a)(2)", True),  # a section covers its paragraphs
        ("RBAC 121.135(a)", "RBAC 121.135(a)", True),
        ("RBAC 121.135(a)", "RBAC 121.135", False),  # the section text is above (a)
        ("RBAC 121.135(a)", "RBAC 121.135(b)", False),
        ("RBAC 121.135", "RBAC 121.1351", False),  # not a prefix of the section number
        ("RBAC 121.135", "RBAC 135.135", False),  # same section number in another RBAC
    ],
)
def test_covers(expected: str, hit: str, covered: bool) -> None:
    assert covers(parse_citation(expected), parse_citation(hit)) is covered


def test_first_hit_rank_takes_the_first_hit_of_any_expected_citation() -> None:
    hits = ["RBAC 121.137(b)", "RBAC 135.151(a)", "RBAC 121.359(a)"]

    assert first_hit_rank(hits, ["RBAC 121.359", "RBAC 135.151"]) == 2
    assert first_hit_rank(hits, ["RBAC 121.645"]) is None


def test_summary_averages_over_all_questions() -> None:
    metrics = summarize([1, 2, None, 7])

    assert metrics == {
        "hit@1": 0.25,
        "hit@3": 0.5,
        "hit@10": 0.75,
        "mrr": pytest.approx((1 + 1 / 2 + 1 / 7) / 4),
    }


class CountingEmbedder(HashingEmbedder):
    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    def embed_query(self, text: str) -> list[float]:
        self.calls += 1
        return super().embed_query(text)


def test_question_vectors_are_embedded_once_and_kept_on_disk(tmp_path: Path) -> None:
    inner = CountingEmbedder()
    path = tmp_path / "vectors.json"

    first = CachingEmbedder(inner, path).embed_query("combustível")
    again = CachingEmbedder(inner, path).embed_query("combustível")  # a new run, same file

    assert first == again
    assert inner.calls == 1


def test_each_strategy_reports_where_it_found_the_answer(connection: psycopg.Connection) -> None:
    embed_test_document(connection)
    case = RetrievalCase(
        id="test",
        question="composição que facilite revisões",
        rbac="121",
        expected=["RBAC 121.135(a)(2)"],
    )

    ranks = rank_case(connection, HashingEmbedder(), case)

    assert ranks == {"lexical": 1, "semantic": 1, "hybrid": 1}


def test_offline_runs_use_the_cache_and_name_any_missing_question(tmp_path: Path) -> None:
    path = tmp_path / "vectors.json"
    CachingEmbedder(HashingEmbedder(), path).embed_query("combustível")  # cached as "hashing-test"
    offline = CachingEmbedder(OfflineEmbedder("hashing-test"), path)

    assert offline.embed_query("combustível") == HashingEmbedder().embed_query("combustível")
    with pytest.raises(RuntimeError, match="'gelo' is not in"):
        offline.embed_query("gelo")
