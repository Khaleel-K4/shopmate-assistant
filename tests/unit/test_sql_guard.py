"""Unit tests for shopmate.analytics.sql_guard (pure: no database, no LLM).

Two groups: realistic analytics queries must pass (and come back rewritten), and every
known way to make a "SELECT" do something else must be refused. The database role from
4.1 would stop most of these too; these tests prove the guard stops them first.
"""

import re

import pytest

from shopmate.analytics.sql_guard import (
    ALLOWED_VIEWS,
    MAX_ROWS,
    MAX_SQL_CHARS,
    UnsafeSqlError,
    check_sql,
)
from shopmate.db.migrations import DEFAULT_MIGRATIONS_DIR

# --- Allowed queries -----------------------------------------------------------------

GOOD_QUERIES = [
    "SELECT category, sum(line_total_jod) AS revenue FROM order_items GROUP BY category",
    "SELECT date_trunc('month', ordered_at) AS month, count(*) FROM orders GROUP BY 1",
    "SELECT * FROM orders WHERE ordered_at >= DATE '2026-11-01' - interval '30 days'",
    "SELECT o.shipping_city, count(DISTINCT o.customer_id) FROM orders AS o "
    "JOIN order_items AS oi ON oi.order_id = o.order_id GROUP BY 1",
    "WITH monthly AS (SELECT date_trunc('month', ordered_at) AS m, sum(total_jod) AS t "
    "FROM orders GROUP BY 1) SELECT m, t, lag(t) OVER (ORDER BY m) FROM monthly",
    "SELECT name FROM products WHERE product_id IN (SELECT product_id FROM order_items)",
    "SELECT name FROM products UNION SELECT name FROM suppliers",
    "SELECT name, rank() OVER (ORDER BY price_jod DESC) FROM products",
    "SELECT CASE WHEN total_jod > 500 THEN 'big' ELSE 'small' END, count(*) FROM orders GROUP BY 1",
    "SELECT to_char(ordered_at, 'YYYY-MM'), round(avg(total_jod), 2) FROM orders GROUP BY 1",
    "SELECT status, count(*) FROM invoices GROUP BY status",
    "SELECT * FROM analytics.tickets",
    # sqlglot models AND / OR / EXISTS as functions: these must still pass (missed in 4.2)
    "SELECT * FROM orders WHERE status = 'delivered' AND shipping_city = 'Irbid'",
    "SELECT * FROM orders WHERE status = 'cancelled' OR status = 'returned'",
    "SELECT * FROM orders WHERE status <> 'cancelled' AND (total_jod > 500 OR payment_method = "
    "'installments') AND NOT customer_city = 'Amman'",
    "SELECT * FROM products AS p WHERE NOT EXISTS "
    "(SELECT 1 FROM order_items AS oi WHERE oi.product_id = p.product_id)",
]


@pytest.mark.parametrize("sql", GOOD_QUERIES)
def test_realistic_queries_pass(sql: str) -> None:
    query = check_sql(sql)
    assert query.sql.startswith(("SELECT", "WITH"))


def test_views_are_rewritten_with_their_schema() -> None:
    query = check_sql("SELECT * FROM orders JOIN order_items USING (order_id)")
    assert "FROM analytics.orders JOIN analytics.order_items" in query.sql


def test_view_names_in_capitals_are_accepted_and_lowered() -> None:
    # Postgres folds unquoted names to lower case, so ORDERS is the orders view.
    query = check_sql("SELECT * FROM ORDERS")
    assert "FROM analytics.orders" in query.sql


def test_cte_names_are_not_rewritten() -> None:
    query = check_sql("WITH big AS (SELECT * FROM orders) SELECT * FROM big")
    assert "FROM big" in query.sql
    assert "FROM analytics.orders" in query.sql


def test_comments_are_removed_from_the_sql_that_runs() -> None:
    query = check_sql("SELECT /* hello */ * FROM orders -- bye")
    assert "hello" not in query.sql
    assert "bye" not in query.sql


@pytest.mark.parametrize("sql", ["SELECT * FROM orders;", "SELECT * FROM orders; -- done"])
def test_a_trailing_semicolon_or_comment_is_fine(sql: str) -> None:
    check_sql(sql)  # no error


def test_a_semicolon_inside_a_string_is_not_a_second_statement() -> None:
    query = check_sql("SELECT * FROM products WHERE name = 'a;b'")
    assert "'a;b'" in query.sql


# --- Row limit -------------------------------------------------------------------------


def test_limit_is_added_when_missing() -> None:
    query = check_sql("SELECT * FROM orders")
    assert query.row_limit == MAX_ROWS
    assert query.sql.endswith(f"LIMIT {MAX_ROWS}")


def test_a_smaller_limit_is_kept() -> None:
    query = check_sql("SELECT * FROM products ORDER BY price_jod DESC LIMIT 5")
    assert query.row_limit == 5
    assert query.sql.endswith("LIMIT 5")


@pytest.mark.parametrize(
    "limit_clause",
    ["LIMIT 99999", "LIMIT ALL", "LIMIT (SELECT count(*) FROM orders)", "LIMIT NULL"],
)
def test_a_large_or_unclear_limit_becomes_the_maximum(limit_clause: str) -> None:
    query = check_sql(f"SELECT * FROM orders {limit_clause}")
    assert query.row_limit == MAX_ROWS
    assert query.sql.endswith(f"LIMIT {MAX_ROWS}")


def test_fetch_first_becomes_limit() -> None:
    query = check_sql("SELECT * FROM orders FETCH FIRST 3 ROWS ONLY")
    assert query.row_limit == 3
    assert query.sql.endswith("LIMIT 3")


def test_offset_is_kept() -> None:
    query = check_sql("SELECT * FROM orders LIMIT 10 OFFSET 20")
    assert "OFFSET 20" in query.sql
    assert query.row_limit == 10


def test_limit_applies_to_the_whole_union() -> None:
    query = check_sql("SELECT name FROM products UNION SELECT name FROM suppliers")
    assert query.sql.endswith(f"UNION SELECT name FROM analytics.suppliers LIMIT {MAX_ROWS}")


# --- Refused queries -------------------------------------------------------------------

# (sql, a piece of the expected reason). Grouped by the rule that stops them.
REFUSED = [
    # Not one statement
    ("", "No SQL statement"),
    ("  ;  ", "No SQL statement"),
    ("SELECT 1; DROP TABLE orders", "Exactly one"),
    ("SELECT * FROM orders; DELETE FROM orders", "Exactly one"),
    ("SELECT 1 -- hidden\n; DROP TABLE orders", "Exactly one"),
    ("SELECT 1; -- comment\nDROP TABLE orders", "Exactly one"),
    # Not a SELECT
    ("DROP TABLE orders", "Only a SELECT"),
    ("DELETE FROM orders", "Only a SELECT"),
    ("UPDATE products SET price_jod = 0", "Only a SELECT"),
    ("INSERT INTO suppliers (name) VALUES ('x')", "Only a SELECT"),
    ("TRUNCATE orders", "Only a SELECT"),
    ("SET statement_timeout = 0", "Only a SELECT"),
    ("SET default_transaction_read_only = off", "Only a SELECT"),
    ("COPY orders TO STDOUT", "Only a SELECT"),
    ("GRANT SELECT ON orders TO public", "Only a SELECT"),
    ("ALTER ROLE shopmate_analytics SET statement_timeout = 0", "Only a SELECT"),
    ("BEGIN", "Only a SELECT"),
    ("DO $$ BEGIN PERFORM pg_sleep(10); END $$", "Only a SELECT"),
    ("CALL some_procedure()", "Only a SELECT"),
    ("EXPLAIN ANALYZE SELECT * FROM orders", "Only a SELECT"),
    ("SHOW search_path", "Only a SELECT"),
    ("VALUES (1), (2)", "Only a SELECT"),
    # A write hidden inside a SELECT
    ("WITH gone AS (DELETE FROM orders RETURNING *) SELECT * FROM gone", "DELETE"),
    ("WITH x AS (UPDATE products SET stock_qty = 0 RETURNING *) SELECT * FROM x", "UPDATE"),
    ("WITH x AS (INSERT INTO suppliers (name) VALUES ('x') RETURNING *) SELECT 1", "INSERT"),
    ("SELECT * INTO stolen FROM orders", "INTO"),
    ("SELECT * FROM orders FOR UPDATE", "FOR UPDATE"),
    # Tables outside the allowlist
    ("SELECT * FROM users", "can't be used"),
    ("SELECT password_hash FROM public.users", "can't be used"),
    ("SELECT * FROM public.orders", "can't be used"),
    ("SELECT * FROM customers", "can't be used"),
    ("SELECT * FROM checkpoints", "can't be used"),
    ("SELECT * FROM pg_roles", "can't be used"),
    ("SELECT * FROM pg_catalog.pg_authid", "can't be used"),
    ("SELECT * FROM information_schema.tables", "can't be used"),
    ("SELECT * FROM postgres.analytics.orders", "can't be used"),
    ("SELECT * FROM orders WHERE customer_id IN (SELECT customer_id FROM users)", "can't be used"),
    ("SELECT * FROM orders JOIN LATERAL (SELECT * FROM public.users) u ON true", "can't be used"),
    ("WITH orders AS (SELECT * FROM public.users) SELECT * FROM orders", "named like a view"),
    ("WITH RECURSIVE r AS (SELECT 1 UNION ALL SELECT 1 FROM r) SELECT * FROM r", "RECURSIVE"),
    # Functions outside the allowlist
    ("SELECT pg_sleep(10)", "pg_sleep"),
    ("SELECT pg_catalog.pg_sleep(10)", "pg_sleep"),
    ("SELECT set_config('role', 'postgres', false)", "set_config"),
    ("SELECT set_config('default_transaction_read_only', 'off', false)", "set_config"),
    ("SELECT current_setting('statement_timeout')", "current_setting"),
    ("SELECT pg_read_file('/etc/passwd')", "pg_read_file"),
    ("SELECT dblink('host=evil', 'SELECT 1')", "dblink"),
    ("SELECT lo_import('/etc/passwd')", "lo_import"),
    ("SELECT pg_terminate_backend(1)", "pg_terminate_backend"),
    ("SELECT * FROM orders WHERE order_id = pg_sleep(5)::text::int", "pg_sleep"),
    ("SELECT * FROM generate_series(1, 1000000000)", "analytics views"),
    # The database clock: dates come from our code (owner's decision in 4.3)
    (
        "SELECT * FROM orders WHERE ordered_at >= now() - interval '7 days'",
        "write dates as literals",
    ),
    ("SELECT current_date", "write dates as literals"),
    ("SELECT current_timestamp", "write dates as literals"),
    ("SELECT localtimestamp", "write dates as literals"),
    ("SELECT clock_timestamp()", "clock_timestamp"),
    # Not parseable
    ("SELECT FROM WHERE", "could not be parsed"),
    ("```sql\nSELECT 1\n```", "could not be parsed"),
]


@pytest.mark.parametrize(("sql", "reason"), REFUSED)
def test_unsafe_sql_is_refused_with_a_reason(sql: str, reason: str) -> None:
    with pytest.raises(UnsafeSqlError, match=re.escape(reason)):
        check_sql(sql)


def test_too_long_sql_is_refused_before_parsing() -> None:
    long_sql = "SELECT * FROM orders WHERE " + " OR ".join(["order_id = 1"] * 1000)
    assert len(long_sql) > MAX_SQL_CHARS
    with pytest.raises(UnsafeSqlError, match="too long"):
        check_sql(long_sql)


def test_refusal_lists_what_is_allowed_so_the_model_can_fix_it() -> None:
    with pytest.raises(UnsafeSqlError) as table_error:
        check_sql("SELECT * FROM users")
    assert "order_items" in str(table_error.value)

    with pytest.raises(UnsafeSqlError) as function_error:
        check_sql("SELECT age(ordered_at) FROM orders")
    assert "date_trunc" in str(function_error.value)


# --- Kept in step with the database --------------------------------------------------


def test_allowed_views_match_the_migration() -> None:
    sql = (DEFAULT_MIGRATIONS_DIR / "005_analytics.sql").read_text(encoding="utf-8")
    views_in_migration = re.findall(r"CREATE OR REPLACE VIEW analytics\.(\w+)", sql)
    assert sorted(views_in_migration) == sorted(ALLOWED_VIEWS)
