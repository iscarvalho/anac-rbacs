import os
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import psycopg
import pytest

from anac_rbacs.db import connect, migrate
from anac_rbacs.extraction import Line, read_lines

RAW_DIR = Path("data/raw")


@dataclass(frozen=True)
class CorpusDocument:
    file_name: str
    rbac: str
    amendment: int
    lines: list[Line]


def _read_or_skip(file_name: str) -> list[Line]:
    path = RAW_DIR / file_name
    if not path.exists():
        pytest.skip("raw PDFs are not versioned")
    return read_lines(path)


@pytest.fixture(scope="session")
def rbac_121_lines() -> list[Line]:
    """Raw lines of RBAC 121 EMD 25, read once per test run."""
    return _read_or_skip("rbac-121-em-25.pdf")


# The three documents come from different ANAC systems and have different layouts.
_CORPUS = [
    ("rbac-121-em-24.pdf", "121", 24),
    ("rbac-121-em-25.pdf", "121", 25),
    ("rbac-135-em-15.pdf", "135", 15),
]
_document_cache: dict[str, CorpusDocument] = {}


@pytest.fixture(scope="session", params=_CORPUS, ids=[name for name, _, _ in _CORPUS])
def corpus_document(request: pytest.FixtureRequest, rbac_121_lines: list[Line]) -> CorpusDocument:
    """Each corpus PDF in turn, so a test runs once per document."""
    file_name, rbac, amendment = request.param
    if file_name not in _document_cache:
        lines = rbac_121_lines if file_name == "rbac-121-em-25.pdf" else _read_or_skip(file_name)
        _document_cache[file_name] = CorpusDocument(file_name, rbac, amendment, lines)
    return _document_cache[file_name]


@pytest.fixture(scope="session")
def migrated_database() -> None:
    try:
        with connect() as connection:
            migrate(connection)
    except psycopg.OperationalError:
        if os.environ.get("CI"):
            raise  # in CI a missing database must fail the run, not skip half of it
        pytest.skip("database not running: docker compose up -d --wait")


@pytest.fixture
def connection(migrated_database: None) -> Iterator[psycopg.Connection]:
    """A connection whose changes are rolled back after each test.

    The outer transaction turns the code's own `with connection.transaction():` blocks into
    savepoints; without it, the first such block would open and commit a real transaction.
    """
    with connect() as connection, connection.transaction(force_rollback=True):
        yield connection


@pytest.fixture
def anyio_backend() -> str:
    """Run `@pytest.mark.anyio` tests on asyncio."""
    return "asyncio"
