"""Unit tests for shopmate.db.connection (no database: psycopg.connect is faked)."""

from typing import Any

import psycopg
import pytest
from pydantic import SecretStr

from shopmate.db import connection
from shopmate.db.connection import DatabaseConnectionError, describe_database, open_connection

URL = SecretStr("postgresql://postgres.ref:TOP-SECRET@pooler.example.com:5432/postgres")


def refuse_login(*args: Any, **kwargs: Any) -> None:
    """What psycopg does on a wrong password (its message never contains the password)."""
    raise psycopg.OperationalError("FATAL: password authentication failed for user")


def test_failed_login_keeps_the_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(connection.psycopg, "connect", refuse_login)

    with pytest.raises(DatabaseConnectionError, match="password authentication failed"):
        open_connection(URL)


def test_failed_login_drops_psycopgs_traceback(monkeypatch: pytest.MonkeyPatch) -> None:
    # psycopg's frames hold the full URL as an argument, and pytest prints frame
    # arguments. With the original error suppressed, those frames are never shown.
    monkeypatch.setattr(connection.psycopg, "connect", refuse_login)

    with pytest.raises(DatabaseConnectionError) as error:
        open_connection(URL)
    assert error.value.__suppress_context__
    assert error.value.__cause__ is None
    assert "TOP-SECRET" not in str(error.value)


@pytest.mark.parametrize("failure", [psycopg.ProgrammingError, psycopg.OperationalError])
def test_connection_errors_hide_driver_details(
    monkeypatch: pytest.MonkeyPatch, failure: type[psycopg.Error]
) -> None:
    def fail(*args: Any, **kwargs: Any) -> None:
        raise failure(f"Driver rejected {URL.get_secret_value()}")

    monkeypatch.setattr(connection.psycopg, "connect", fail)
    with pytest.raises(DatabaseConnectionError) as exc:
        open_connection(URL)
    assert exc.value.__suppress_context__
    assert "TOP-SECRET" not in str(exc.value)


def test_failed_login_is_still_an_operational_error(monkeypatch: pytest.MonkeyPatch) -> None:
    # The scripts catch psycopg.OperationalError to print "is the project paused?".
    monkeypatch.setattr(connection.psycopg, "connect", refuse_login)

    with pytest.raises(psycopg.OperationalError):
        open_connection(URL)


def test_passes_the_url_timeout_and_autocommit(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    def fake_connect(*args: Any, **kwargs: Any) -> str:
        calls.append((args, kwargs))
        return "a connection"

    monkeypatch.setattr(connection.psycopg, "connect", fake_connect)

    assert open_connection(URL, autocommit=True) == "a connection"
    assert calls == [
        (
            (URL.get_secret_value(),),
            {"autocommit": True, "connect_timeout": connection.CONNECT_TIMEOUT_SECONDS},
        )
    ]


def test_describe_database_names_user_host_and_database() -> None:
    assert describe_database(URL) == "postgres.ref @ pooler.example.com:5432/postgres"


def test_describe_database_never_shows_the_password() -> None:
    assert "TOP-SECRET" not in describe_database(URL)


def test_describe_database_reads_the_key_value_form_too() -> None:
    url = SecretStr("host=localhost port=5432 user=postgres password=TOP-SECRET dbname=shop")

    assert describe_database(url) == "postgres @ localhost:5432/shop"


def test_describe_database_marks_missing_parts() -> None:
    assert describe_database(SecretStr("postgresql://db.example.com")) == "? @ db.example.com:?/?"


def test_describe_database_hides_an_unreadable_url() -> None:
    # libpq's error for this URL quotes the whole URL, password included
    # ('... in URI: "postgresql://user:TOP-SECRET@[::1/db"'), so its message is never shown.
    description = describe_database(SecretStr("postgresql://user:TOP-SECRET@[::1/db"))

    assert description == "(the database URL can't be read)"
