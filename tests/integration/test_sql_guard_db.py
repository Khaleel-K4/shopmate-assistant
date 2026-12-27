"""Integration test: SQL rewritten by the guard really runs on Postgres (Phase 4.2).

The unit tests prove what the guard accepts and refuses. They can't prove that the SQL
sqlglot writes back is valid Postgres: it re-spells some things (round(avg(x), 2)
becomes ROUND(CAST(AVG(x) AS DECIMAL), 2), date_trunc('month', ...) becomes
DATE_TRUNC('MONTH', ...)). This runs realistic queries through the guard and then on
the real database, as the read-only analytics role.

Opt-in only: uv run pytest -m integration (needs ANALYTICS_DATABASE_URL in .env).
"""

import psycopg
import pytest

from shopmate.analytics.sql_guard import check_sql

pytestmark = pytest.mark.integration

REALISTIC_QUERIES = [
    "SELECT category, sum(line_total_jod) AS revenue FROM order_items "
    "GROUP BY category ORDER BY revenue DESC",
    "SELECT date_trunc('month', ordered_at) AS month, count(*) FROM orders "
    "WHERE ordered_at >= DATE '2026-11-01' - interval '12 months' GROUP BY 1 ORDER BY 1",
    "SELECT to_char(ordered_at, 'YYYY-MM') AS month, round(avg(total_jod), 2) FROM orders "
    "GROUP BY 1 ORDER BY 1",
    "SELECT extract(year FROM ordered_at)::int AS year, count(*) FROM orders GROUP BY 1",
    "SELECT o.shipping_city, count(DISTINCT o.customer_id) AS customers FROM orders AS o "
    "JOIN order_items AS oi ON oi.order_id = o.order_id GROUP BY 1 ORDER BY 2 DESC",
    "WITH monthly AS (SELECT date_trunc('month', ordered_at) AS m, sum(total_jod) AS t "
    "FROM orders GROUP BY 1) SELECT m, t, lag(t) OVER (ORDER BY m) AS previous FROM monthly",
    "SELECT name, price_jod, rank() OVER (ORDER BY price_jod DESC) FROM products LIMIT 5",
    "SELECT CASE WHEN total_jod > 500 THEN 'big' ELSE 'small' END AS size, count(*) "
    "FROM orders GROUP BY 1",
    "SELECT status, count(*), coalesce(sum(total_jod), 0) FROM invoices GROUP BY status",
    "SELECT string_agg(name, ', ') FROM suppliers",
    "SELECT name FROM products WHERE stock_qty < 5 UNION SELECT name FROM suppliers",
    "SELECT status, count(*) FROM tickets GROUP BY status FETCH FIRST 3 ROWS ONLY",
]


@pytest.mark.parametrize("sql", REALISTIC_QUERIES)
def test_guarded_sql_runs_on_postgres(analytics_read_conn: psycopg.Connection, sql: str) -> None:
    # analytics_read_conn (tests/integration/conftest.py): one shared read-only login.
    query = check_sql(sql)
    with analytics_read_conn.transaction(force_rollback=True):
        rows = analytics_read_conn.execute(query.sql).fetchall()
    assert len(rows) <= query.row_limit
