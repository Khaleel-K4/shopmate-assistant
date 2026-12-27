"""Integration tests: what the read-only analytics role can and can't do (Phase 4.1).

Opt-in only: uv run pytest -m integration
Needs ANALYTICS_DATABASE_URL in .env and `scripts/migrate.py` run with
ANALYTICS_DB_PASSWORD set; otherwise these tests are skipped.

Safe for the dev database: every write attempt runs inside a transaction that is rolled
back, so even if a GRANT were wrong, nothing would be left behind.
"""

from collections.abc import Iterator

import psycopg
import pytest
from psycopg import errors

from shopmate.config import get_settings
from shopmate.db.analytics_role import ANALYTICS_ROLE, get_analytics_connection

pytestmark = pytest.mark.integration

ANALYTICS_VIEWS = (
    "products",
    "orders",
    "order_items",
    "tickets",
    "suppliers",
    "invoices",
    "invoice_items",
)

# Personal data and customer-written text that no analytics view may expose.
FORBIDDEN_COLUMNS = {"full_name", "email", "phone", "password_hash", "subject", "message"}

# Each would change data or the schema if the role had the privilege. The analytics
# writes target single-table views on purpose: Postgres can write THROUGH those to the
# table underneath, so only the missing GRANT stops them. (A view with a JOIN, like
# analytics.orders, can't be written through at all, so it would prove nothing.)
WRITE_ATTEMPTS = (
    "INSERT INTO analytics.suppliers (name) VALUES ('Evil Supplier')",
    "UPDATE analytics.products SET stock_qty = 0",
    "DELETE FROM analytics.products",
    "INSERT INTO public.tickets (customer_id, subject, message) VALUES (1, 'x', 'x')",
    "UPDATE public.users SET role = 'staff'",
    "DELETE FROM public.orders",
    "TRUNCATE public.order_items",
    "DROP VIEW analytics.orders",
    "CREATE TABLE analytics.evil (id INT)",
    "CREATE TABLE public.evil (id INT)",
)

# Tables holding secrets or personal data: even reading them must fail.
SECRET_READS = (
    "SELECT password_hash FROM public.users",
    "SELECT email, phone FROM public.customers",
    "SELECT message FROM public.tickets",
    "SELECT * FROM public.checkpoints",  # chat memory
    "SELECT rolpassword FROM pg_authid",  # the server's own password hashes
)


@pytest.fixture(scope="module")
def analytics_login_works() -> None:
    """Log in ONCE before any test here; if that fails, every test fails without retrying.

    Why: each failed login counts against Supabase's pooler. On 2026-11-12 a wrong
    password in .env made all 31 tests try again (x3 pooler addresses each), and the
    pooler blocked the user ("ECIRCUITBREAKER too many authentication failures").
    pytest remembers a module fixture's error and reports it for every test that needs
    it, so a wrong password now costs one login attempt, not 31.
    """
    if get_settings().analytics_database_url is None:
        pytest.skip("ANALYTICS_DATABASE_URL is not set in .env")
    with get_analytics_connection():
        pass


@pytest.fixture
def conn(analytics_login_works: None) -> Iterator[psycopg.Connection]:
    """A connection as the analytics role, exactly as the app will open it."""
    with get_analytics_connection() as connection:
        yield connection


@pytest.fixture
def read_write_conn(conn: psycopg.Connection) -> psycopg.Connection:
    """The same connection with the read-only default switched OFF.

    The role is read-only by default, which alone would stop every write with
    "read-only transaction". Turning that layer off proves the other layer (the
    missing GRANTs) stops the writes on its own: we want "permission denied".
    """
    conn.autocommit = True
    conn.execute("SET default_transaction_read_only = off")
    return conn


def test_logged_in_as_the_analytics_role(conn: psycopg.Connection) -> None:
    row = conn.execute("SELECT session_user, current_user").fetchone()
    assert row == (ANALYTICS_ROLE, ANALYTICS_ROLE)


def test_role_settings_are_applied_at_login(conn: psycopg.Connection) -> None:
    assert conn.execute("SHOW statement_timeout").fetchone() == ("5s",)
    assert conn.execute("SHOW default_transaction_read_only").fetchone() == ("on",)


@pytest.mark.parametrize("view", ANALYTICS_VIEWS)
def test_can_read_every_analytics_view(conn: psycopg.Connection, view: str) -> None:
    row = conn.execute(f"SELECT count(*) FROM analytics.{view}").fetchone()
    assert row is not None and row[0] >= 0


def test_views_expose_no_personal_data_or_customer_text(conn: psycopg.Connection) -> None:
    rows = conn.execute(
        "SELECT table_name, column_name FROM information_schema.columns "
        "WHERE table_schema = 'analytics'"
    ).fetchall()
    assert {table for table, _ in rows} == set(ANALYTICS_VIEWS)
    leaked = [(table, column) for table, column in rows if column in FORBIDDEN_COLUMNS]
    assert leaked == []


@pytest.mark.parametrize("statement", WRITE_ATTEMPTS)
def test_writes_fail_with_permission_denied(
    read_write_conn: psycopg.Connection, statement: str
) -> None:
    # Even if a grant regresses and the statement succeeds, discard every change.
    with (
        pytest.raises(errors.InsufficientPrivilege),
        read_write_conn.transaction(force_rollback=True),
    ):
        read_write_conn.execute(statement)


# Things NO grant can forbid: Postgres lets every role change its own settings and
# password, and create temporary tables. Only the read-only transaction stops these.
# (Measured on 2026-11-12: with read-only switched off, all three succeed.)
READ_ONLY_ONLY_BLOCKS = (
    "ALTER ROLE shopmate_analytics SET statement_timeout = 0",  # would remove the timeout
    "ALTER ROLE shopmate_analytics PASSWORD 'hijacked'",
    "CREATE TEMP TABLE scratch (id INT)",
)


@pytest.mark.parametrize("statement", READ_ONLY_ONLY_BLOCKS)
def test_read_only_default_blocks_what_grants_cant(
    conn: psycopg.Connection, statement: str
) -> None:
    # force_rollback: even if the statement got through, nothing would be kept.
    with pytest.raises(errors.ReadOnlySqlTransaction), conn.transaction(force_rollback=True):
        conn.execute(statement)


@pytest.mark.parametrize("statement", SECRET_READS)
def test_secret_tables_cannot_be_read(conn: psycopg.Connection, statement: str) -> None:
    with pytest.raises(errors.InsufficientPrivilege):
        conn.execute(statement)
    conn.rollback()


def test_no_table_outside_analytics_is_readable(conn: psycopg.Connection) -> None:
    # Checks every table in the database, so a table added later without thinking
    # about this role is covered too. (System catalogs are readable by every role in
    # Postgres; the SQL guard in 4.2 blocks those.)
    # Reading a table needs BOTH a SELECT grant on it and USAGE on its schema. Supabase
    # grants SELECT on extensions.pg_stat_statements to everyone, but the role has no
    # USAGE on the `extensions` schema, so that view is still out of reach.
    readable = conn.execute(
        """
        SELECT n.nspname || '.' || c.relname
        FROM pg_class AS c
        JOIN pg_namespace AS n ON n.oid = c.relnamespace
        WHERE c.relkind IN ('r', 'p', 'v', 'm', 'f')
          AND n.nspname NOT IN ('analytics', 'pg_catalog', 'information_schema')
          AND has_table_privilege(c.oid, 'SELECT')
          AND has_schema_privilege(n.oid, 'USAGE')
        """
    ).fetchall()
    assert readable == []


def test_nothing_anywhere_is_writable(conn: psycopg.Connection) -> None:
    writable = conn.execute(
        """
        SELECT n.nspname || '.' || c.relname
        FROM pg_class AS c
        JOIN pg_namespace AS n ON n.oid = c.relnamespace
        WHERE c.relkind IN ('r', 'p', 'v', 'm', 'f')
          AND n.nspname NOT IN ('pg_catalog', 'information_schema')
          AND has_table_privilege(c.oid, 'INSERT, UPDATE, DELETE, TRUNCATE')
        """
    ).fetchall()
    assert writable == []


def test_slow_query_is_cancelled_by_the_timeout(conn: psycopg.Connection) -> None:
    with pytest.raises(errors.QueryCanceled):
        conn.execute("SELECT pg_sleep(10)")  # cancelled after 5 s
    conn.rollback()
