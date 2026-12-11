from collections.abc import Iterator

import psycopg
import pytest

from anac_rbacs.db import connect, migrate


@pytest.fixture
def connection(migrated_database: None) -> Iterator[psycopg.Connection]:
    """A plain connection, outside a transaction: migrate() commits on its own."""
    with connect() as connection:
        yield connection


def test_migrations_are_idempotent(connection: psycopg.Connection) -> None:
    migrate(connection)

    assert migrate(connection) == []


def test_portuguese_search_matches_singular_and_plural(connection: psycopg.Connection) -> None:
    row = connection.execute(
        "SELECT to_tsvector('portuguese', 'requisitos de habilitação dos tripulantes')"
        " @@ plainto_tsquery('portuguese', 'requisito habilitações tripulante')"
    ).fetchone()

    assert row == (True,)
