import psycopg
import pytest

from anac_rbacs.db import connect, migrate


@pytest.fixture
def connection() -> psycopg.Connection:
    try:
        return connect()
    except psycopg.OperationalError:
        pytest.skip("database not running: docker compose up -d --wait")


def test_migrations_are_idempotent(connection: psycopg.Connection) -> None:
    migrate(connection)

    assert migrate(connection) == []


def test_portuguese_search_matches_singular_and_plural(connection: psycopg.Connection) -> None:
    row = connection.execute(
        "SELECT to_tsvector('portuguese', 'requisitos de habilitação dos tripulantes')"
        " @@ plainto_tsquery('portuguese', 'requisito habilitações tripulante')"
    ).fetchone()

    assert row == (True,)
