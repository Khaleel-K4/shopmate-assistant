"""Integration tests: the read-only executor on the real database (Phase 4.4).

The queries here are built as SafeQuery directly, skipping the guard on purpose: these
tests check the executor's own layer, as if the guard had let something through.

The connection has the role's defaults SWITCHED OFF (read-only off, no timeout), the
state a session could get into (4.1 showed a session can change its own defaults).
The executor must still be read-only and time-limited, because it sets both itself
for every transaction.

Opt-in only: uv run pytest -m integration (needs ANALYTICS_DATABASE_URL in .env).
"""

from collections.abc import Iterator

import psycopg
import pytest

from shopmate.analytics.executor import QueryError, run_read_only
from shopmate.analytics.sql_guard import SafeQuery
from shopmate.config import get_settings
from shopmate.db.analytics_role import get_analytics_connection

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def loosened_conn() -> Iterator[psycopg.Connection]:
    """An analytics connection whose session defaults were switched off. One login."""
    if get_settings().analytics_database_url is None:
        pytest.skip("ANALYTICS_DATABASE_URL is not set in .env")
    with get_analytics_connection() as connection:
        connection.autocommit = True  # so these SETs last for the whole session
        connection.execute("SET default_transaction_read_only = off")
        connection.execute("SET statement_timeout = 0")  # 0 = no limit
        yield connection


def test_returns_column_names_and_rows(loosened_conn: psycopg.Connection) -> None:
    query = SafeQuery(sql="SELECT status, count(*) AS orders FROM analytics.orders "
                      "GROUP BY status ORDER BY status", row_limit=200)  # fmt: skip

    result = run_read_only(loosened_conn, query)

    assert result.columns == ("status", "orders")
    assert ("delivered", 211) in result.rows


def test_reads_at_most_row_limit_rows_even_without_a_limit(
    loosened_conn: psycopg.Connection,
) -> None:
    query = SafeQuery(sql="SELECT order_id FROM analytics.orders", row_limit=3)

    assert len(run_read_only(loosened_conn, query).rows) == 3


def test_stays_read_only_with_the_default_switched_off(loosened_conn: psycopg.Connection) -> None:
    # No GRANT can stop a temp table (4.1); only a read-only transaction does.
    query = SafeQuery(sql="CREATE TEMP TABLE scratch (id INT)", row_limit=200)

    with pytest.raises(QueryError, match="read-only transaction"):
        run_read_only(loosened_conn, query)


def test_keeps_its_timeout_with_the_default_switched_off(loosened_conn: psycopg.Connection) -> None:
    query = SafeQuery(sql="SELECT pg_sleep(10)", row_limit=200)  # cancelled after 5 s

    with pytest.raises(QueryError, match="statement timeout"):
        run_read_only(loosened_conn, query)


def test_postgres_itself_refuses_two_statements(loosened_conn: psycopg.Connection) -> None:
    # Behind the guard's own rule: a prepared statement can hold only one command.
    query = SafeQuery(sql="SELECT 1; SELECT 2", row_limit=200)

    with pytest.raises(QueryError, match="multiple commands"):
        run_read_only(loosened_conn, query)


def test_a_bad_column_gives_postgres_short_message(loosened_conn: psycopg.Connection) -> None:
    query = SafeQuery(sql="SELECT revenue FROM analytics.orders", row_limit=200)

    with pytest.raises(QueryError) as error:
        run_read_only(loosened_conn, query)
    assert str(error.value).startswith('column "revenue" does not exist')
    assert "SELECT revenue" not in str(error.value)  # not the whole error text


def test_the_connection_is_usable_after_an_error(loosened_conn: psycopg.Connection) -> None:
    with pytest.raises(QueryError):
        run_read_only(loosened_conn, SafeQuery(sql="SELECT nope", row_limit=200))

    result = run_read_only(loosened_conn, SafeQuery(sql="SELECT 1 AS one", row_limit=200))
    assert result.rows == ((1,),)


def test_percent_signs_in_the_sql_are_fine(loosened_conn: psycopg.Connection) -> None:
    # No query parameters are passed, so psycopg leaves % alone (LIKE needs it).
    query = SafeQuery(
        sql="SELECT name FROM analytics.products WHERE name LIKE 'Apple%' LIMIT 1", row_limit=200
    )

    assert run_read_only(loosened_conn, query).rows[0][0].startswith("Apple")


def test_refuses_a_connection_inside_a_transaction(loosened_conn: psycopg.Connection) -> None:
    with loosened_conn.transaction(force_rollback=True), pytest.raises(ValueError, match="idle"):
        run_read_only(loosened_conn, SafeQuery(sql="SELECT 1", row_limit=200))


def test_a_closed_connection_is_not_a_query_error() -> None:
    # A dead connection isn't the SQL's fault, so it must not be sent to the model.
    with get_analytics_connection() as conn:
        pass  # leaving the block closes it

    with pytest.raises(psycopg.OperationalError) as error:
        run_read_only(conn, SafeQuery(sql="SELECT 1", row_limit=200))
    assert not isinstance(error.value, QueryError)
