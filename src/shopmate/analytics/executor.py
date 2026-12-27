"""Runs SQL that passed the guard, as the read-only analytics role (Phase 4.4).

The role already has read-only transactions and a 5 s timeout as DEFAULTS
(005_analytics.sql). But a session can switch defaults off, and in 4.1 we measured that
with read-only off the role can even `ALTER ROLE` itself (no timeout, new password). So
this module doesn't rely on defaults. Every query runs like this:

    BEGIN;
    SET TRANSACTION READ ONLY;              -- for this transaction, whatever the defaults
    SET LOCAL statement_timeout = '5s';     -- for this transaction only
    <the guard's SQL, as a prepared statement>
    ROLLBACK;                               -- nothing to keep: it only read

Once a transaction is read-only, a SELECT can't make it writable, so the guard (which
allows only one SELECT) and this wrapper close the gap together.

Also enforced here, not only in the SQL:
* At most `row_limit` rows are read (fetchmany), even if the LIMIT were missing.
* The SQL is sent as a prepared statement (prepare=True), and Postgres refuses a
  prepared statement that holds more than one command. So "SELECT 1; DROP ..." fails
  in Postgres itself too, behind the guard's own one-statement rule.
"""

from dataclasses import dataclass
from typing import Any

import psycopg
from psycopg import pq

from shopmate.analytics.sql_guard import SafeQuery

# Same value as the role's default (005_analytics.sql), set again per transaction.
STATEMENT_TIMEOUT = "5s"


@dataclass(frozen=True)
class QueryResult:
    """What a query returned: column names, and rows as Python values."""

    columns: tuple[str, ...]
    rows: tuple[tuple[Any, ...], ...]


class QueryError(Exception):
    """Postgres refused or stopped the query (bad column, wrong type, timeout ...).

    Its message is Postgres's own short explanation, and the SQL flow (agents/sql_flow.py)
    gives it back to the model so it can write a corrected query.
    """


def run_read_only(conn: psycopg.Connection, query: SafeQuery) -> QueryResult:
    """Run `query` in its own read-only, time-limited transaction and return the rows.

    `conn` must be idle (not inside a transaction), so the BEGIN below is really ours
    and SET TRANSACTION applies to it. Raises QueryError when Postgres rejects the SQL;
    connection problems (no sqlstate) are raised as they are: rewriting the SQL
    wouldn't fix them.
    """
    # A closed connection is left for psycopg to report ("the connection is closed"):
    # that's the true problem, not an open transaction.
    if not conn.closed and conn.info.transaction_status != pq.TransactionStatus.IDLE:
        raise ValueError("run_read_only needs an idle connection (no open transaction)")

    try:
        # force_rollback: the transaction is always rolled back, never committed.
        with conn.transaction(force_rollback=True):
            conn.execute("SET TRANSACTION READ ONLY")
            conn.execute(f"SET LOCAL statement_timeout = '{STATEMENT_TIMEOUT}'")
            cursor = conn.execute(query.sql, prepare=True)
            columns = tuple(column.name for column in cursor.description or ())
            rows = tuple(cursor.fetchmany(query.row_limit))
    except psycopg.Error as error:
        if error.sqlstate is None:
            # e.g. the connection dropped: not a problem with the SQL.
            raise
        raise QueryError(postgres_message(error)) from error

    return QueryResult(columns=columns, rows=rows)


def postgres_message(error: psycopg.Error) -> str:
    """Postgres's short message plus its hint, if any (e.g. "Perhaps you meant ...").

    Only the primary message, not the full error text, which repeats the whole query.
    """
    message = error.diag.message_primary or str(error)
    if error.diag.message_hint:
        message = f"{message} (hint: {error.diag.message_hint})"
    return message
