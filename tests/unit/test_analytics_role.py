"""Unit tests for shopmate.db.analytics_role (no database: tiny fakes stand in for it).

The real permission checks (INSERT denied, timeout, ...) need a real Postgres and live
in tests/integration/test_analytics_permissions.py.
"""

from typing import Any

import pytest
from pydantic import SecretStr

from shopmate.db import analytics_role
from shopmate.db.analytics_role import (
    ANALYTICS_ROLE,
    AnalyticsNotConfiguredError,
    WrongAnalyticsRoleError,
    ensure_analytics_role,
    get_analytics_connection,
)


class FakeResult:
    """What conn.execute() returns: only fetchone() is needed here."""

    def __init__(self, row: tuple[Any, ...] | None) -> None:
        self.row = row

    def fetchone(self) -> tuple[Any, ...] | None:
        return self.row


class FakeConnection:
    """A connection that answers `SELECT session_user` with a fixed role name."""

    def __init__(self, session_user: str) -> None:
        self.session_user = session_user
        self.closed = False
        self.rolled_back = False

    def execute(self, query: str) -> FakeResult:
        assert query == "SELECT session_user"
        return FakeResult((self.session_user,))

    def rollback(self) -> None:
        self.rolled_back = True

    def close(self) -> None:
        self.closed = True


class FakeSettings:
    """Only the one setting get_analytics_connection() reads."""

    def __init__(self, url: str | None) -> None:
        self.analytics_database_url = SecretStr(url) if url is not None else None


def use_fakes(monkeypatch: pytest.MonkeyPatch, url: str | None, connection: FakeConnection) -> None:
    """Make get_analytics_connection() see `url` and get `connection` when it connects."""
    monkeypatch.setattr(analytics_role, "get_settings", lambda: FakeSettings(url))
    monkeypatch.setattr(analytics_role, "open_connection", lambda *args, **kwargs: connection)


def test_role_name_matches_the_migration() -> None:
    # The name is written in two places (SQL file and Python); they must agree.
    from shopmate.db.migrations import DEFAULT_MIGRATIONS_DIR

    sql = (DEFAULT_MIGRATIONS_DIR / "005_analytics.sql").read_text(encoding="utf-8")
    assert f"CREATE ROLE {ANALYTICS_ROLE} NOLOGIN" in sql


def test_accepts_the_analytics_role() -> None:
    ensure_analytics_role(FakeConnection(ANALYTICS_ROLE))  # no error


@pytest.mark.parametrize("role", ["postgres", "service_role", "shopmate_analytics_x", ""])
def test_refuses_any_other_role(role: str) -> None:
    with pytest.raises(WrongAnalyticsRoleError, match="must log in as 'shopmate_analytics'"):
        ensure_analytics_role(FakeConnection(role))


def test_missing_url_gives_a_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    use_fakes(monkeypatch, None, FakeConnection(ANALYTICS_ROLE))

    with pytest.raises(AnalyticsNotConfiguredError, match="ANALYTICS_DATABASE_URL"):
        get_analytics_connection()


def test_admin_url_is_refused_and_the_connection_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    # The dangerous mistake: the admin URL pasted into ANALYTICS_DATABASE_URL.
    admin_connection = FakeConnection("postgres")
    use_fakes(monkeypatch, "postgresql://postgres:pw@h/db", admin_connection)

    with pytest.raises(WrongAnalyticsRoleError):
        get_analytics_connection()
    assert admin_connection.closed


def test_good_url_returns_a_clean_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    connection = FakeConnection(ANALYTICS_ROLE)
    use_fakes(monkeypatch, "postgresql://shopmate_analytics:pw@h/db", connection)

    assert get_analytics_connection() is connection
    assert not connection.closed
    assert connection.rolled_back  # the check's transaction was ended
