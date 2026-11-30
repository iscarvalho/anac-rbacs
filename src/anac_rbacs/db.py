"""Database connection and schema migrations."""

from importlib.resources import files

import psycopg

from anac_rbacs.settings import Settings


def connect(settings: Settings | None = None) -> psycopg.Connection:
    return psycopg.connect((settings or Settings()).database_url)


def migrate(connection: psycopg.Connection) -> list[str]:
    """Apply, in order, the migrations not applied yet. Returns the names applied now."""
    connection.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        " name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
    )
    applied = {row[0] for row in connection.execute("SELECT name FROM schema_migrations")}
    pending = sorted(
        (
            resource
            for resource in files("anac_rbacs.migrations").iterdir()
            if resource.name.endswith(".sql") and resource.name not in applied
        ),
        key=lambda resource: resource.name,
    )

    for migration in pending:
        with connection.transaction():
            connection.execute(migration.read_text(encoding="utf-8"))
            connection.execute("INSERT INTO schema_migrations (name) VALUES (%s)", [migration.name])
    connection.commit()
    return [migration.name for migration in pending]


if __name__ == "__main__":
    with connect() as connection:
        print("applied:", migrate(connection) or "nothing, schema is up to date")
