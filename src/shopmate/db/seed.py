"""Write the fake store data (from fake_data.py) and the known suppliers into the database.

Rows in the generated data refer to each other by natural keys (customer email,
product SKU) because their database IDs don't exist yet. While inserting, we collect
the IDs Postgres hands out and use them to fill in the foreign keys.
"""

from collections.abc import Sequence
from typing import Any

import psycopg
from psycopg import sql

from shopmate.auth.passwords import hash_password
from shopmate.db.demo_users import DemoUser
from shopmate.db.fake_data import FakeCustomer, FakeOrder, FakeProduct, StoreData
from shopmate.db.users import insert_user
from shopmate.invoices.fake_invoices import Supplier
from shopmate.invoices.review import normalize_supplier_name

# Every table the seed owns. tickets, invoices and invoice_items get no seed rows, but
# they're emptied on reset because their rows point at customers, orders, users or
# suppliers that are about to be replaced.
STORE_TABLES = (
    "customers",
    "products",
    "orders",
    "order_items",
    "tickets",
    "users",
    "suppliers",
    "invoices",
    "invoice_items",
)

# RESTART IDENTITY sets the ID counters back to their start values, so the first
# order is always #1001 in every environment (dev, CI, prod). Without it, IDs would
# depend on history: Postgres never gives back an ID, even from a rolled-back insert.
TRUNCATE_STORE_TABLES_SQL = (
    "TRUNCATE customers, products, orders, order_items, tickets, users,"
    " suppliers, invoices, invoice_items RESTART IDENTITY"
)


class DatabaseNotEmptyError(Exception):
    """Raised instead of seeding on top of existing data, which would mix two datasets."""


def seed_database(
    conn: psycopg.Connection,
    data: StoreData,
    demo_users: Sequence[DemoUser],
    suppliers: Sequence[Supplier],
    reset: bool = False,
) -> None:
    """Fill the store tables with `data`, the login `demo_users` and the known
    `suppliers`, in one transaction.

    reset=False (the default) refuses if the tables already have rows.
    reset=True deletes all existing store rows first. Destructive: dev databases only.
    """
    with conn.transaction():
        if not reset and count_store_rows(conn) > 0:
            raise DatabaseNotEmptyError(
                "The store tables already contain data. Use --reset to replace it."
            )
        # On empty tables this deletes nothing; it's here to restart the ID counters.
        conn.execute(TRUNCATE_STORE_TABLES_SQL)

        customer_ids = insert_customers(conn, data.customers)
        product_ids = insert_products(conn, data.products)
        order_ids = insert_orders(conn, data.orders, customer_ids)
        insert_order_items(conn, data.orders, order_ids, product_ids)
        insert_demo_users(conn, demo_users, customer_ids)
        insert_suppliers(conn, suppliers)


def count_store_rows(conn: psycopg.Connection) -> int:
    """Return the total number of rows across all store tables."""
    total = 0
    for table in STORE_TABLES:
        # Table names can't be %s parameters; sql.Identifier quotes them safely.
        query = sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table))
        total += conn.execute(query).fetchone()[0]
    return total


def insert_customers(conn: psycopg.Connection, customers: list[FakeCustomer]) -> dict[str, int]:
    """Insert the customers and return {email: new customer id}."""
    rows = [(c.full_name, c.email, c.phone, c.city, c.created_at) for c in customers]
    ids = insert_returning_ids(
        conn,
        "INSERT INTO customers (full_name, email, phone, city, created_at)"
        " VALUES (%s, %s, %s, %s, %s) RETURNING id",
        rows,
    )
    return {customer.email: new_id for customer, new_id in zip(customers, ids, strict=True)}


def insert_products(conn: psycopg.Connection, products: list[FakeProduct]) -> dict[str, int]:
    """Insert the products and return {sku: new product id}."""
    rows = [(p.sku, p.name, p.category, p.price_jod, p.stock_qty) for p in products]
    ids = insert_returning_ids(
        conn,
        "INSERT INTO products (sku, name, category, price_jod, stock_qty)"
        " VALUES (%s, %s, %s, %s, %s) RETURNING id",
        rows,
    )
    return {product.sku: new_id for product, new_id in zip(products, ids, strict=True)}


def insert_orders(
    conn: psycopg.Connection, orders: list[FakeOrder], customer_ids: dict[str, int]
) -> list[int]:
    """Insert the orders and return their new IDs, in the same order as `orders`."""
    rows = [
        (
            customer_ids[order.customer_email],
            order.status,
            order.payment_method,
            order.shipping_city,
            order.subtotal_jod,
            order.tax_jod,
            order.total_jod,
            order.created_at,
        )
        for order in orders
    ]
    return insert_returning_ids(
        conn,
        "INSERT INTO orders (customer_id, status, payment_method, shipping_city,"
        " subtotal_jod, tax_jod, total_jod, created_at)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
        rows,
    )


def insert_order_items(
    conn: psycopg.Connection,
    orders: list[FakeOrder],
    order_ids: list[int],
    product_ids: dict[str, int],
) -> None:
    """Insert every item of every order, linked to its order's new ID."""
    rows = [
        (order_id, product_ids[item.product_sku], item.quantity, item.unit_price_jod)
        for order, order_id in zip(orders, order_ids, strict=True)
        for item in order.items
    ]
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO order_items (order_id, product_id, quantity, unit_price_jod)"
            " VALUES (%s, %s, %s, %s)",
            rows,
        )


def insert_demo_users(
    conn: psycopg.Connection, demo_users: Sequence[DemoUser], customer_ids: dict[str, int]
) -> None:
    """Insert the login accounts, storing only an Argon2 hash of each password.

    A KeyError here means a demo user names a customer email the generator didn't
    create; the whole seed transaction then rolls back.
    """
    for user in demo_users:
        customer_id = customer_ids[user.customer_email] if user.customer_email else None
        insert_user(conn, user.email, hash_password(user.password), user.role, customer_id)


def insert_suppliers(conn: psycopg.Connection, suppliers: Sequence[Supplier]) -> None:
    """Insert the suppliers we buy from (the ones the fake invoices come from).

    name_key is computed by the same function the review rule uses, so "known
    supplier" means exactly the same thing in the database and in the rule.
    """
    rows = [(s.name, normalize_supplier_name(s.name), s.tax_number) for s in suppliers]
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO suppliers (name, name_key, tax_number) VALUES (%s, %s, %s)", rows
        )


def insert_returning_ids(
    conn: psycopg.Connection, query: str, rows: Sequence[Sequence[Any]]
) -> list[int]:
    """Run an `INSERT ... RETURNING id` once per row and return the IDs in row order.

    executemany sends all rows in one batch (psycopg's pipeline mode), which matters
    over the network to Supabase: 300 separate round trips would take seconds.
    With returning=True, results() gives one result per row, in the order sent.
    """
    with conn.cursor() as cur:
        cur.executemany(query, rows, returning=True)
        return [result.fetchone()[0] for result in cur.results()]
