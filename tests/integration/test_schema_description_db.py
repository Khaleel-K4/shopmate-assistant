"""Integration test: the schema description matches the real database (Phase 4.3).

A description that names a column the view doesn't have, or an example that doesn't
run, would teach the model broken SQL. This reads the truth from Postgres, as the
read-only analytics role.

Opt-in only: uv run pytest -m integration (needs ANALYTICS_DATABASE_URL in .env).
"""

import psycopg
import pytest

from shopmate.analytics.schema_description import (
    CATEGORIES,
    CITIES,
    EXAMPLES,
    ORDER_STATUSES,
    PAYMENT_METHODS,
    VIEWS,
    Example,
    View,
)
from shopmate.analytics.sql_guard import check_sql

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("view", VIEWS, ids=lambda view: view.name)
def test_described_columns_match_the_database(
    analytics_read_conn: psycopg.Connection, view: View
) -> None:
    rows = analytics_read_conn.execute(
        "SELECT column_name, data_type FROM information_schema.columns "
        "WHERE table_schema = 'analytics' AND table_name = %s ORDER BY ordinal_position",
        (view.name,),
    ).fetchall()
    described = [(column.name, column.type) for column in view.columns]
    assert described == rows


@pytest.mark.parametrize("example", EXAMPLES, ids=lambda example: example.question)
def test_every_example_runs_on_the_database(
    analytics_read_conn: psycopg.Connection, example: Example
) -> None:
    query = check_sql(example.sql)
    with analytics_read_conn.transaction(force_rollback=True):
        analytics_read_conn.execute(query.sql).fetchall()


@pytest.mark.parametrize(
    ("sql", "described"),
    [
        ("SELECT DISTINCT status FROM analytics.orders", ORDER_STATUSES),
        ("SELECT DISTINCT payment_method FROM analytics.orders", PAYMENT_METHODS),
        ("SELECT DISTINCT category FROM analytics.products", CATEGORIES),
        ("SELECT DISTINCT shipping_city FROM analytics.orders", CITIES),
        ("SELECT DISTINCT customer_city FROM analytics.orders", CITIES),
    ],
)
def test_every_value_in_the_data_is_described(
    analytics_read_conn: psycopg.Connection, sql: str, described: tuple[str, ...]
) -> None:
    # A value missing from the list would make the model guess its spelling.
    values = {row[0] for row in analytics_read_conn.execute(sql).fetchall()}
    assert values <= set(described)
