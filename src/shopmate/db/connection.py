"""Opening connections to PostgreSQL.

Every module that needs the database goes through `get_connection()`, so the
connection settings (URL, timeout) live in one place. The API also opens one connection
per request for now: simple, and fine for a demo's traffic. A connection pool
(psycopg_pool) is the upgrade if request volume ever makes connecting the bottleneck.
"""

import psycopg
from psycopg.conninfo import conninfo_to_dict
from pydantic import SecretStr

from shopmate.config import get_settings

# Seconds to wait for the server before giving up. A paused Supabase free project
# never answers, and without a timeout the script would just hang.
CONNECT_TIMEOUT_SECONDS = 10


class DatabaseConnectionError(psycopg.OperationalError):
    """Couldn't connect (wrong password, no internet, paused Supabase project, ...).

    A subclass of psycopg.OperationalError, so every `except psycopg.OperationalError`
    in the scripts keeps working. The difference: it carries no traceback from inside
    psycopg (see open_connection).
    """


def open_connection(url: SecretStr, autocommit: bool = False) -> psycopg.Connection:
    """Connect to `url`, without ever letting the password reach an error report.

    Driver frames can hold the original URL and malformed connection strings can
    appear verbatim in parser errors. Suppress both in diagnostics.
    """
    try:
        return psycopg.connect(
            url.get_secret_value(), autocommit=autocommit, connect_timeout=CONNECT_TIMEOUT_SECONDS
        )
    except psycopg.ProgrammingError:
        raise DatabaseConnectionError("Invalid database connection settings") from None
    except psycopg.OperationalError as error:
        # Retain a useful diagnostic without echoing connection details.
        if "password authentication failed" in str(error):
            raise DatabaseConnectionError("Database password authentication failed") from None
        raise DatabaseConnectionError("Could not connect to the database") from None


def describe_database(url: SecretStr) -> str:
    """Say which database a URL points at, WITHOUT its password.

    The setup scripts print this before they touch anything, so a run against the wrong
    database (dev instead of prod, or the other way round) is visible at once. On
    Supabase the user name holds the project id ("postgres.<project-ref>"), which is
    what tells two projects apart.
    """
    try:
        parts = conninfo_to_dict(url.get_secret_value())
    except psycopg.ProgrammingError:
        # Its message could quote the URL, password included, so it isn't shown.
        return "(the database URL can't be read)"
    user = parts.get("user", "?")
    host = parts.get("host", "?")
    port = parts.get("port", "?")
    dbname = parts.get("dbname", "?")
    return f"{user} @ {host}:{port}/{dbname}"


def get_connection(autocommit: bool = False) -> psycopg.Connection:
    """Open a new connection to the database in DATABASE_URL.

    Use it in a `with` block: on exit psycopg commits if no error happened, rolls
    back if one did, and closes the connection.

        with get_connection() as conn:
            conn.execute("SELECT 1")

    autocommit=True means each statement is committed on its own, unless it runs
    inside an explicit `with conn.transaction():` block. The migration runner uses
    that to give every migration file its own clear BEGIN ... COMMIT.
    """
    return open_connection(get_settings().database_url, autocommit=autocommit)
