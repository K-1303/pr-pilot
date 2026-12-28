from pathlib import Path

import psycopg


def migrate(database_url: str) -> None:
    migrations = Path(__file__).resolve().parents[4] / "migrations"
    with psycopg.connect(database_url) as connection:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations "
            "(filename text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
        )
        for path in sorted(migrations.glob("*.sql")):
            applied = connection.execute(
                "SELECT 1 FROM schema_migrations WHERE filename = %s",
                (path.name,),
            ).fetchone()
            if applied:
                continue
            connection.execute(path.read_text())
            connection.execute(
                "INSERT INTO schema_migrations (filename) VALUES (%s)",
                (path.name,),
            )
