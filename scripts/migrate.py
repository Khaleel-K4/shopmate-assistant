"""Apply pending database migrations to the database in DATABASE_URL.

Usage (from the repository root, so .env is found):
    uv run python scripts/migrate.py

Safe to run any number of times: files already applied are skipped.

Then it lets LangGraph create/upgrade its conversation-memory tables (their schema
belongs to the library, not to db/migrations/) and turns on RLS for them.

Last, if ANALYTICS_DB_PASSWORD is set in .env, it lets the read-only analytics role log
in with that password (the migration creates the role without a login, because a
password can't be committed).
"""

import sys

import psycopg

from shopmate.agents.memory import CHECKPOINTER_TABLES, setup_checkpointer_tables
from shopmate.config import get_settings
from shopmate.db.analytics_role import ANALYTICS_ROLE, enable_analytics_login
from shopmate.db.connection import describe_database, get_connection
from shopmate.db.migrations import apply_migrations


def main() -> int:
    """Run the migrations and print what happened. Returns the process exit code."""
    print(f"Database: {describe_database(get_settings().database_url)}")
    analytics_password = get_settings().analytics_db_password
    try:
        with get_connection(autocommit=True) as conn:
            applied = apply_migrations(conn)
            if analytics_password is not None:
                enable_analytics_login(conn, analytics_password.get_secret_value())
        setup_checkpointer_tables()
    except psycopg.OperationalError as error:
        # Usually: wrong DATABASE_URL, no internet, or the Supabase project is paused.
        print(f"Could not connect to the database: {error}", file=sys.stderr)
        print("Check DATABASE_URL in .env and that the Supabase project isn't paused.")
        return 1

    if applied:
        for name in applied:
            print(f"Applied {name}")
    else:
        print("Database is up to date, nothing to apply.")
    print(f"Conversation memory tables ready, RLS on: {', '.join(CHECKPOINTER_TABLES)}")
    if analytics_password is None:
        print(f"ANALYTICS_DB_PASSWORD not set: {ANALYTICS_ROLE} can't log in (Phase 4 needs it).")
    else:
        print(f"{ANALYTICS_ROLE} can log in (password from ANALYTICS_DB_PASSWORD).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
