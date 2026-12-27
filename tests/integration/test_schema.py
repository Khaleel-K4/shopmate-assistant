"""Integration tests: apply the migrations to the real database in DATABASE_URL.

Opt-in only: uv run pytest -m integration
Safe for the dev database: migrations are idempotent, and the constraint test rolls
its rows back so nothing is left behind.
"""

from collections.abc import Iterator
from decimal import Decimal

import psycopg
import pytest

from shopmate.db.connection import get_connection
from shopmate.db.migrations import apply_migrations

pytestmark = pytest.mark.integration

EXPECTED_TABLES = {
    "customers",
    "products",
    "orders",
    "order_items",
    "tickets",
    "users",
    "suppliers",
    "invoices",
    "invoice_items",
}


@pytest.fixture
def conn() -> Iterator[psycopg.Connection]:
    """A migrated database connection (autocommit, as the runner requires)."""
    with get_connection(autocommit=True) as connection:
        apply_migrations(connection)
        yield connection


def test_second_run_applies_nothing(conn: psycopg.Connection) -> None:
    # The fixture already ran the migrations once, so this run must find nothing to do.
    assert apply_migrations(conn) == []


def test_all_tables_exist_with_row_level_security(conn: psycopg.Connection) -> None:
    rows = conn.execute(
        """
        SELECT c.relname, c.relrowsecurity
        FROM pg_class AS c
        JOIN pg_namespace AS n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public' AND c.relkind = 'r'
        """
    ).fetchall()
    rls_by_table = dict(rows)

    missing = EXPECTED_TABLES - rls_by_table.keys()
    assert not missing, f"Tables missing: {missing}"
    for table in EXPECTED_TABLES:
        assert rls_by_table[table] is True, f"RLS is off for {table}"


def test_order_total_that_does_not_add_up_is_rejected(conn: psycopg.Connection) -> None:
    with pytest.raises(psycopg.errors.CheckViolation), conn.transaction(force_rollback=True):
        customer_id = conn.execute(
            """
            INSERT INTO customers (full_name, email, phone, city)
            VALUES ('Test Customer', 'constraint-test@example.com', '0790000000', 'Amman')
            RETURNING id
            """
        ).fetchone()[0]
        conn.execute(
            """
            INSERT INTO orders (customer_id, status, payment_method, shipping_city,
                                subtotal_jod, tax_jod, total_jod)
            VALUES (%s, 'pending', 'card', 'Amman', %s, %s, %s)
            """,
            # 100.000 + 16.000 is 116.000, not 120.000.
            (customer_id, Decimal("100.000"), Decimal("16.000"), Decimal("120.000")),
        )
    # The failed transaction was rolled back, so the test customer is gone too.
    leftover = conn.execute(
        "SELECT count(*) FROM customers WHERE email = 'constraint-test@example.com'"
    ).fetchone()[0]
    assert leftover == 0


@pytest.mark.parametrize(
    ("role", "has_customer"),
    [("staff", True), ("customer", False), ("admin", False)],
)
def test_user_role_must_match_customer_link(
    conn: psycopg.Connection, role: str, has_customer: bool
) -> None:
    """Staff with a customer_id, a customer without one, or an unknown role: all refused."""
    with pytest.raises(psycopg.errors.CheckViolation), conn.transaction(force_rollback=True):
        customer_id = conn.execute(
            """
            INSERT INTO customers (full_name, email, phone, city)
            VALUES ('Test Customer', 'user-constraint-test@example.com', '0790000000', 'Amman')
            RETURNING id
            """
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO users (email, password_hash, role, customer_id) VALUES (%s, %s, %s, %s)",
            (
                "user-constraint-test@example.com",
                "not-a-real-hash",
                role,
                customer_id if has_customer else None,
            ),
        )


def test_user_email_must_be_lower_case(conn: psycopg.Connection) -> None:
    with pytest.raises(psycopg.errors.CheckViolation), conn.transaction(force_rollback=True):
        conn.execute(
            "INSERT INTO users (email, password_hash, role) VALUES (%s, %s, 'staff')",
            ("Mixed.Case@Example.com", "not-a-real-hash"),
        )
