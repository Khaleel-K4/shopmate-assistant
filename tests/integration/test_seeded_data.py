"""Integration tests: check the seeded data that actually landed in the database.

Opt-in only: uv run pytest -m integration
Read-only: these tests never change the database. Run scripts/seed.py first.
"""

from collections.abc import Iterator

import psycopg
import pytest

from shopmate.db.connection import get_connection
from shopmate.db.fake_data import StoreData, generate_store_data

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def data() -> StoreData:
    return generate_store_data()


@pytest.fixture(scope="module")
def conn() -> Iterator[psycopg.Connection]:
    with get_connection() as connection:
        order_count = connection.execute("SELECT count(*) FROM orders").fetchone()[0]
        if order_count == 0:
            pytest.fail("No orders in the database. Run: uv run python scripts/seed.py")
        yield connection


def count(conn: psycopg.Connection, query: str) -> int:
    """Run a SELECT count(*) query and return the number."""
    return conn.execute(query).fetchone()[0]


def test_row_counts_match_the_generator(conn: psycopg.Connection, data: StoreData) -> None:
    item_count = sum(len(order.items) for order in data.orders)

    assert count(conn, "SELECT count(*) FROM customers") == len(data.customers)
    assert count(conn, "SELECT count(*) FROM products") == len(data.products)
    assert count(conn, "SELECT count(*) FROM orders") == len(data.orders)
    assert count(conn, "SELECT count(*) FROM order_items") == item_count


def test_order_ids_are_predictable(conn: psycopg.Connection, data: StoreData) -> None:
    """Order #1001 is the oldest order in every environment, so evals can name IDs."""
    first_id, last_id = conn.execute("SELECT min(id), max(id) FROM orders").fetchone()
    assert first_id == 1001
    assert last_id == 1000 + len(data.orders)


def test_first_order_matches_the_generator(conn: psycopg.Connection, data: StoreData) -> None:
    email, total = conn.execute(
        """
        SELECT c.email, o.total_jod
        FROM orders AS o
        JOIN customers AS c ON c.id = o.customer_id
        WHERE o.id = 1001
        """
    ).fetchone()
    assert email == data.orders[0].customer_email
    assert total == data.orders[0].total_jod


def test_stored_subtotals_equal_the_sum_of_items(conn: psycopg.Connection) -> None:
    mismatches = count(
        conn,
        """
        SELECT count(*)
        FROM orders AS o
        JOIN (
            SELECT order_id, sum(quantity * unit_price_jod) AS items_sum
            FROM order_items
            GROUP BY order_id
        ) AS i ON i.order_id = o.id
        WHERE o.subtotal_jod <> i.items_sum
        """,
    )
    assert mismatches == 0


def test_tax_is_sixteen_percent(conn: psycopg.Connection) -> None:
    # Postgres round() on NUMERIC rounds halves away from zero, i.e. up for money.
    wrong_tax = count(
        conn, "SELECT count(*) FROM orders WHERE tax_jod <> round(subtotal_jod * 0.16, 3)"
    )
    assert wrong_tax == 0


def test_every_order_has_items(conn: psycopg.Connection) -> None:
    empty_orders = count(
        conn,
        """
        SELECT count(*)
        FROM orders AS o
        WHERE NOT EXISTS (SELECT 1 FROM order_items AS i WHERE i.order_id = o.id)
        """,
    )
    assert empty_orders == 0
