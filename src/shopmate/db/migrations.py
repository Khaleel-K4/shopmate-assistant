"""A small migration runner: applies the numbered SQL files in db/migrations/ in order.

How "run it again and nothing happens" works:
* The table `schema_migrations` stores the filename of every migration already applied.
* Each run applies only the files that aren't in that table yet.
* A file and its schema_migrations row are committed in ONE transaction. If the SQL
  fails halfway, both are rolled back, so the database is never half-migrated and the
  file is retried next run.

This is the same idea as Alembic or Flyway, small enough to read in a minute.
Rule: never edit a migration that has been applied; add a new numbered file instead.
"""

import re
from pathlib import Path

import psycopg

# src/shopmate/db/migrations.py -> parents[3] is the repository root.
DEFAULT_MIGRATIONS_DIR = Path(__file__).resolve().parents[3] / "db" / "migrations"

# Three digits, an underscore, then lowercase words: 001_init.sql, 002_users.sql, ...
# Zero-padded numbers make alphabetical order equal numeric order.
MIGRATION_NAME_PATTERN = re.compile(r"^\d{3}_[a-z0-9_]+\.sql$")

CREATE_TRACKING_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    filename    TEXT        PRIMARY KEY,
    applied_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- Same reason as in 001_init.sql: hide it from Supabase's public Data API.
ALTER TABLE schema_migrations ENABLE ROW LEVEL SECURITY;
"""


def list_migration_files(directory: Path = DEFAULT_MIGRATIONS_DIR) -> list[Path]:
    """Return the .sql files in `directory`, sorted in the order they must run.

    Raises ValueError for a badly named file or two files with the same number,
    because either would make the order ambiguous.
    """
    files = sorted(directory.glob("*.sql"), key=lambda path: path.name)

    seen_numbers: set[str] = set()
    for path in files:
        if not MIGRATION_NAME_PATTERN.match(path.name):
            raise ValueError(
                f"Bad migration filename {path.name!r}: expected e.g. '002_add_users.sql'"
            )
        number = path.name[:3]
        if number in seen_numbers:
            raise ValueError(f"Two migrations share the number {number}: rename one of them")
        seen_numbers.add(number)

    return files


def find_pending(files: list[Path], applied: set[str]) -> list[Path]:
    """Return the files whose names aren't in `applied`, keeping their order."""
    return [path for path in files if path.name not in applied]


def get_applied(conn: psycopg.Connection) -> set[str]:
    """Return the filenames recorded in schema_migrations."""
    rows = conn.execute("SELECT filename FROM schema_migrations").fetchall()
    return {row[0] for row in rows}


def apply_migrations(
    conn: psycopg.Connection, directory: Path = DEFAULT_MIGRATIONS_DIR
) -> list[str]:
    """Apply every pending migration and return the names of the files applied.

    `conn` must be opened with autocommit=True, so each `conn.transaction()` below is a
    real BEGIN ... COMMIT rather than a savepoint inside one big transaction.
    """
    if not conn.autocommit:
        raise ValueError("apply_migrations needs a connection opened with autocommit=True")

    with conn.transaction():
        conn.execute(CREATE_TRACKING_TABLE_SQL)

    pending = find_pending(list_migration_files(directory), get_applied(conn))

    applied_now: list[str] = []
    for path in pending:
        sql = path.read_text(encoding="utf-8")
        with conn.transaction():
            # No parameters, so psycopg sends the file as-is and Postgres can run
            # several statements in one go.
            conn.execute(sql)
            conn.execute("INSERT INTO schema_migrations (filename) VALUES (%s)", (path.name,))
        applied_now.append(path.name)

    return applied_now
