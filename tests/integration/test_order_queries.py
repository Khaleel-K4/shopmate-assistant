"""Integration tests: the ownership rule in the real SQL (db/orders.py, db/tickets.py).

Opt-in only: uv run pytest -m integration
Needs the seeded data (scripts/seed.py). Nothing is left behind: ticket tests run in
a transaction that is always rolled back.

Customer A = Hala (owns order #1099), customer B = Ibrahim (owns order #1049).
Their ids are looked up by email, so the tests don't depend on id numbering.
"""

from collections.abc import Iterator

import psycopg
import pytest

from shopmate.db.connection import get_connection
from shopmate.db.orders import customer_owns_order, find_customer_order, list_customer_orders
from shopmate.db.tickets import insert_ticket

pytestmark = pytest.mark.integration

HALA_ORDER = 1099
IBRAHIM_ORDER = 1049
MISSING_ORDER = 99_999_999


class Rollback(Exception):
    """Raised at the end of a transaction block to undo everything inside it."""


@pytest.fixture(scope="module")
def conn() -> Iterator[psycopg.Connection]:
    with get_connection(autocommit=True) as connection:
        yield connection


def customer_id_of(conn: psycopg.Connection, email: str) -> int:
    row = conn.execute("SELECT id FROM customers WHERE email = %s", (email,)).fetchone()
    if row is None:
        pytest.fail(f"{email} not found. Run: uv run python scripts/seed.py --reset")
    return row[0]


@pytest.fixture(scope="module")
def hala(conn: psycopg.Connection) -> int:
    return customer_id_of(conn, "hala.momani19@example.com")


@pytest.fixture(scope="module")
def ibrahim(conn: psycopg.Connection) -> int:
    return customer_id_of(conn, "ibrahim.haddad30@example.com")


def test_customer_sees_own_order_with_items(conn: psycopg.Connection, hala: int) -> None:
    order = find_customer_order(conn, hala, HALA_ORDER)

    assert order is not None
    assert order.order_id == HALA_ORDER
    assert order.items  # every seeded order has items
    assert order.total_jod > 0


def test_other_customers_order_is_not_found(
    conn: psycopg.Connection, hala: int, ibrahim: int
) -> None:
    """Hala asks for Ibrahim's order: same result as an order that doesn't exist."""
    assert find_customer_order(conn, ibrahim, IBRAHIM_ORDER) is not None  # it does exist
    assert find_customer_order(conn, hala, IBRAHIM_ORDER) is None
    assert find_customer_order(conn, hala, MISSING_ORDER) is None


def test_ownership_check(conn: psycopg.Connection, hala: int, ibrahim: int) -> None:
    assert customer_owns_order(conn, hala, HALA_ORDER)
    assert not customer_owns_order(conn, hala, IBRAHIM_ORDER)
    assert not customer_owns_order(conn, ibrahim, HALA_ORDER)


def test_order_list_holds_only_own_orders_newest_first(conn: psycopg.Connection, hala: int) -> None:
    orders = list_customer_orders(conn, hala, limit=10)
    own_ids = {
        row[0] for row in conn.execute("SELECT id FROM orders WHERE customer_id = %s", (hala,))
    }

    assert orders
    assert {order.order_id for order in orders} <= own_ids
    assert IBRAHIM_ORDER not in {order.order_id for order in orders}
    dates = [order.created_at for order in orders]
    assert dates == sorted(dates, reverse=True)


def test_order_list_respects_the_limit(conn: psycopg.Connection, hala: int) -> None:
    assert len(list_customer_orders(conn, hala, limit=2)) == 2


def test_ticket_on_own_order_is_created(conn: psycopg.Connection, hala: int) -> None:
    with pytest.raises(Rollback), conn.transaction():
        ticket_id = insert_ticket(
            conn, hala, "Late delivery", "My order has not arrived yet.", HALA_ORDER
        )
        assert ticket_id is not None
        stored = conn.execute(
            "SELECT customer_id, order_id, status FROM tickets WHERE id = %s", (ticket_id,)
        ).fetchone()
        assert stored == (hala, HALA_ORDER, "open")
        raise Rollback  # undo the insert


def test_ticket_on_someone_elses_order_creates_nothing(conn: psycopg.Connection, hala: int) -> None:
    before = conn.execute("SELECT count(*) FROM tickets").fetchone()[0]

    with pytest.raises(Rollback), conn.transaction():
        ticket_id = insert_ticket(
            conn, hala, "Refund", "Please refund this order now.", IBRAHIM_ORDER
        )
        assert ticket_id is None
        assert conn.execute("SELECT count(*) FROM tickets").fetchone()[0] == before
        raise Rollback
