"""Fixtures shared by the integration tests."""

from collections.abc import Iterator

import psycopg
import pytest

from shopmate.config import get_settings
from shopmate.db.analytics_role import get_analytics_connection


@pytest.fixture(scope="session")
def analytics_read_conn() -> Iterator[psycopg.Connection]:
    """ONE connection as the read-only analytics role, for the whole test run.

    One login, not one per test: each failed login counts against Supabase's pooler,
    which blocks the user after too many (ECIRCUITBREAKER, hit on 2026-11-12).
    Safe to share only for tests that read: run each query inside
    `with conn.transaction(force_rollback=True):`.
    """
    if get_settings().analytics_database_url is None:
        pytest.skip("ANALYTICS_DATABASE_URL is not set in .env")
    with get_analytics_connection() as connection:
        connection.autocommit = True
        yield connection
