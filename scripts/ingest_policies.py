"""Load data/policies/*.md into the policy_chunks table (chunk, embed, store).

Usage (from the repository root, after scripts/migrate.py):
    uv run python scripts/ingest_policies.py

Safe to run any number of times: unchanged files are skipped, changed files are
replaced, deleted files are removed. The first run loads the embedding model.
"""

import sys

import psycopg

from shopmate.config import get_settings
from shopmate.db.connection import describe_database, get_connection
from shopmate.rag.embeddings import get_embeddings
from shopmate.rag.ingest import ingest_policies


def main() -> int:
    """Run the ingest and print what changed. Returns the process exit code."""
    print(f"Database: {describe_database(get_settings().database_url)}")
    print("Loading the embedding model...")
    embeddings = get_embeddings()

    try:
        with get_connection() as conn:
            report = ingest_policies(conn, embeddings)
    except psycopg.errors.UndefinedTable:
        print("Table policy_chunks doesn't exist. Run scripts/migrate.py first.", file=sys.stderr)
        return 1
    except psycopg.OperationalError as error:
        print(f"Could not connect to the database: {error}", file=sys.stderr)
        return 1

    for label, names in [
        ("Added", report.added),
        ("Updated", report.updated),
        ("Unchanged", report.unchanged),
        ("Removed", report.removed),
    ]:
        if names:
            print(f"{label}: {', '.join(names)}")
    print(f"Chunks written this run: {report.chunk_count}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
