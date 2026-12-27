"""The read-only database role behind "Ask your data" (Phase 4).

db/migrations/005_analytics.sql creates the role `shopmate_analytics` with no login,
its views and its grants. Two things can't live in that SQL file, so they live here:

* Turning the login on with a password: the password comes from .env and must never be
  committed. `enable_analytics_login()` is called by scripts/migrate.py.
* Opening a connection AS that role, and refusing to go on if the connection is
  secretly someone else (e.g. ANALYTICS_DATABASE_URL was set to the admin URL by
  mistake, which would quietly give LLM-written SQL full access).
"""

import psycopg
from psycopg import sql

from shopmate.config import get_settings
from shopmate.db.connection import open_connection

# Must match the name in db/migrations/005_analytics.sql.
ANALYTICS_ROLE = "shopmate_analytics"


class AnalyticsNotConfiguredError(RuntimeError):
    """ANALYTICS_DATABASE_URL is missing from .env."""


class WrongAnalyticsRoleError(RuntimeError):
    """The analytics connection logged in as a role other than shopmate_analytics."""


def enable_analytics_login(conn: psycopg.Connection, password: str) -> None:
    """Let the analytics role log in, with `password`.

    Safe to run on every migrate: setting the same password again changes nothing.

    The password is hashed HERE, on our side, by libpq (the same thing psql's
    \\password command does), and only the SCRAM hash is sent to the server. So the
    plain password never appears in an SQL statement that the server might write to
    its logs.
    """
    password_hash = conn.pgconn.encrypt_password(
        password.encode(), ANALYTICS_ROLE.encode(), b"scram-sha-256"
    )
    # ALTER ROLE can't take $1-style parameters, so the values go in as quoted
    # literals. sql.Identifier / sql.Literal do the quoting, never an f-string.
    statement = sql.SQL("ALTER ROLE {role} WITH LOGIN PASSWORD {hash}").format(
        role=sql.Identifier(ANALYTICS_ROLE),
        hash=sql.Literal(password_hash.decode()),
    )
    conn.execute(statement)


def get_analytics_connection() -> psycopg.Connection:
    """Open a connection as the read-only analytics role.

    Use it in a `with` block, like get_connection(). Raises
    AnalyticsNotConfiguredError if ANALYTICS_DATABASE_URL is not set,
    DatabaseConnectionError if the login fails, and WrongAnalyticsRoleError (after
    closing the connection) if the URL logs in as any other role.
    """
    url = get_settings().analytics_database_url
    if url is None:
        raise AnalyticsNotConfiguredError(
            "ANALYTICS_DATABASE_URL is not set in .env (see .env.example)"
        )

    # open_connection keeps the password out of the error if the login fails.
    conn = open_connection(url)
    try:
        ensure_analytics_role(conn)
    except Exception:
        conn.close()
        raise
    # The check above opened a transaction; end it so the caller starts clean.
    conn.rollback()
    return conn


def ensure_analytics_role(conn: psycopg.Connection) -> None:
    """Raise WrongAnalyticsRoleError unless `conn` is logged in as the analytics role.

    session_user, not current_user: session_user is who logged in, and it can't be
    changed by anything the SQL does later. (Through the Supabase pooler the user name
    is "shopmate_analytics.<project-ref>", but inside Postgres it is plain
    "shopmate_analytics".)
    """
    row = conn.execute("SELECT session_user").fetchone()
    logged_in_as = row[0] if row else None
    if logged_in_as != ANALYTICS_ROLE:
        raise WrongAnalyticsRoleError(
            f"ANALYTICS_DATABASE_URL must log in as {ANALYTICS_ROLE!r}, "
            f"not {logged_in_as!r}. Never use the admin DATABASE_URL here."
        )
