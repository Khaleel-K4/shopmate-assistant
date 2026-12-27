"""Read queries on a customer's own orders.

The ownership rule lives HERE, inside the SQL: every query filters on both the order
id and `customer_id`. An order that belongs to someone else is simply not found, so
it is impossible for a caller to forget an "is this yours?" check afterwards, and
the result can't hint that the order exists (architecture rule 2).
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

import psycopg

# The orders.id column is BIGINT. Larger numbers can't be an order, and passing one
# to Postgres would raise "out of range" instead of a clean "not found".
MAX_ORDER_ID = 9_223_372_036_854_775_807


@dataclass(frozen=True)
class OrderItemLine:
    product_name: str
    quantity: int


@dataclass(frozen=True)
class OrderDetails:
    order_id: int
    status: str
    payment_method: str
    shipping_city: str
    total_jod: Decimal
    created_at: datetime
    items: tuple[OrderItemLine, ...]


@dataclass(frozen=True)
class OrderSummary:
    order_id: int
    status: str
    total_jod: Decimal
    created_at: datetime


def find_customer_order(
    conn: psycopg.Connection, customer_id: int, order_id: int
) -> OrderDetails | None:
    """Return the order if it exists AND belongs to `customer_id`; otherwise None.

    "Doesn't exist" and "belongs to another customer" both return None on purpose.
    """
    row = conn.execute(
        """
        SELECT id, status, payment_method, shipping_city, total_jod, created_at
        FROM orders
        WHERE id = %s AND customer_id = %s
        """,
        (order_id, customer_id),
    ).fetchone()
    if row is None:
        return None

    item_rows = conn.execute(
        """
        SELECT p.name, i.quantity
        FROM order_items AS i
        JOIN products AS p ON p.id = i.product_id
        WHERE i.order_id = %s
        ORDER BY p.name
        """,
        (order_id,),
    ).fetchall()
    items = tuple(OrderItemLine(name, quantity) for name, quantity in item_rows)

    order_id, status, payment_method, shipping_city, total_jod, created_at = row
    return OrderDetails(
        order_id=order_id,
        status=status,
        payment_method=payment_method,
        shipping_city=shipping_city,
        total_jod=total_jod,
        created_at=created_at,
        items=items,
    )


def list_customer_orders(
    conn: psycopg.Connection, customer_id: int, limit: int
) -> list[OrderSummary]:
    """Return the customer's most recent orders, newest first."""
    rows = conn.execute(
        """
        SELECT id, status, total_jod, created_at
        FROM orders
        WHERE customer_id = %s
        ORDER BY created_at DESC, id DESC
        LIMIT %s
        """,
        (customer_id, limit),
    ).fetchall()
    return [OrderSummary(*row) for row in rows]


def customer_owns_order(conn: psycopg.Connection, customer_id: int, order_id: int) -> bool:
    """True if the order exists and belongs to `customer_id`."""
    row = conn.execute(
        "SELECT 1 FROM orders WHERE id = %s AND customer_id = %s",
        (order_id, customer_id),
    ).fetchone()
    return row is not None
