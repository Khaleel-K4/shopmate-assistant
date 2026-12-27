"""Integration tests: the demo logins that scripts/seed.py wrote to the database.

Opt-in only: uv run pytest -m integration
Read-only. Run scripts/migrate.py and scripts/seed.py first.
"""

from collections.abc import Iterator

import psycopg
import pytest

from shopmate.auth.passwords import verify_password
from shopmate.db.connection import get_connection
from shopmate.db.demo_users import DEMO_USERS, DemoUser
from shopmate.db.users import get_user_by_email

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def conn() -> Iterator[psycopg.Connection]:
    with get_connection() as connection:
        user_count = connection.execute("SELECT count(*) FROM users").fetchone()[0]
        if user_count == 0:
            pytest.fail("No users in the database. Run: uv run python scripts/seed.py --reset")
        yield connection


@pytest.mark.parametrize("demo", DEMO_USERS, ids=lambda demo: demo.email)
def test_demo_user_can_log_in_with_its_password(conn: psycopg.Connection, demo: DemoUser) -> None:
    user = get_user_by_email(conn, demo.email)

    assert user is not None
    assert user.role == demo.role
    assert verify_password(demo.password, user.password_hash)


def test_only_hashes_are_stored(conn: psycopg.Connection) -> None:
    hashes = [row[0] for row in conn.execute("SELECT password_hash FROM users").fetchall()]
    passwords = {demo.password for demo in DEMO_USERS}

    assert all(h.startswith("$argon2id$") for h in hashes)
    assert not passwords & set(hashes)


def test_customer_logins_point_at_the_customer_with_the_same_email(
    conn: psycopg.Connection,
) -> None:
    mismatches = conn.execute(
        """
        SELECT count(*)
        FROM users AS u
        JOIN customers AS c ON c.id = u.customer_id
        WHERE u.email <> c.email
        """
    ).fetchone()[0]
    assert mismatches == 0
