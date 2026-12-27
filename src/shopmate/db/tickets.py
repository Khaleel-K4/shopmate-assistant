"""Writing support tickets.

A ticket may mention an order. The tickets table only checks that the order exists
(a foreign key), not whose it is, so the ownership check is done here, in the same
transaction as the insert (see the comment in 001_init.sql).
"""

import psycopg

from shopmate.db.orders import customer_owns_order


def insert_ticket(
    conn: psycopg.Connection,
    customer_id: int,
    subject: str,
    message: str,
    order_id: int | None = None,
) -> int | None:
    """Create an open ticket and return its id.

    Returns None, and creates nothing, if `order_id` is given but is not one of this
    customer's orders. The caller reports that exactly like a missing order.
    """
    if order_id is not None and not customer_owns_order(conn, customer_id, order_id):
        return None

    row = conn.execute(
        """
        INSERT INTO tickets (customer_id, order_id, subject, message)
        VALUES (%s, %s, %s, %s)
        RETURNING id
        """,
        (customer_id, order_id, subject, message),
    ).fetchone()
    return row[0]
