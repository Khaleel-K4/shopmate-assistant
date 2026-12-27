"""API tests for /auth/login, /auth/me and the staff-only guard. No database:
users come from an in-memory dict, and the JWT settings are test values.
"""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Annotated

import httpx
import pytest
from fastapi import Depends
from fastapi.testclient import TestClient

from shopmate.api.app import create_app
from shopmate.api.auth import LOGIN_FAILED_MESSAGE, UNAVAILABLE_MESSAGE, get_user_lookup
from shopmate.auth.dependencies import AuthConfig, get_auth_config, require_staff
from shopmate.auth.passwords import hash_password
from shopmate.auth.tokens import TokenUser, create_access_token
from shopmate.db.users import UserRecord

TEST_CONFIG = AuthConfig(
    secret_key="unit-test-secret-key-at-least-32-chars",
    token_lifetime=timedelta(minutes=60),
)


@pytest.fixture(scope="module")
def users() -> dict[str, UserRecord]:
    """Two fake accounts. Hashing is slow on purpose, so do it once per module."""
    return {
        "hala@example.com": UserRecord(
            id=1,
            email="hala@example.com",
            password_hash=hash_password("demo1234"),
            role="customer",
            customer_id=19,
        ),
        "staff@example.com": UserRecord(
            id=4,
            email="staff@example.com",
            password_hash=hash_password("staff1234"),
            role="staff",
            customer_id=None,
        ),
    }


@pytest.fixture
def client(users: dict[str, UserRecord]) -> Iterator[TestClient]:
    app = create_app(load_models_on_startup=False)
    # Same normalisation as the real lookup (db/users.py).
    app.dependency_overrides[get_user_lookup] = lambda: (
        lambda email: users.get(email.strip().lower())
    )
    app.dependency_overrides[get_auth_config] = lambda: TEST_CONFIG

    # A route that exists only in this test app, to exercise require_staff.
    @app.get("/test/staff-only")
    def staff_only(user: Annotated[TokenUser, Depends(require_staff)]) -> dict[str, str]:
        return {"ok": "yes"}

    with TestClient(app) as test_client:
        yield test_client


def login(client: TestClient, email: str, password: str) -> httpx.Response:
    return client.post("/auth/login", json={"email": email, "password": password})


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# --- /auth/login --------------------------------------------------------------------


def test_good_login_returns_a_token_that_works(client: TestClient) -> None:
    response = login(client, "hala@example.com", "demo1234")

    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["role"] == "customer"
    assert body["expires_in"] == 3600

    me = client.get("/auth/me", headers=bearer(body["access_token"]))
    assert me.status_code == 200
    assert me.json() == {"user_id": 1, "customer_id": 19, "role": "customer"}


def test_email_is_case_and_space_insensitive(client: TestClient) -> None:
    assert login(client, "  Hala@Example.COM ", "demo1234").status_code == 200


def test_staff_login_has_no_customer_id(client: TestClient) -> None:
    token = login(client, "staff@example.com", "staff1234").json()["access_token"]

    me = client.get("/auth/me", headers=bearer(token)).json()
    assert me == {"user_id": 4, "customer_id": None, "role": "staff"}


def test_wrong_password_is_401(client: TestClient) -> None:
    response = login(client, "hala@example.com", "wrong-password")

    assert response.status_code == 401
    assert response.json() == {"detail": LOGIN_FAILED_MESSAGE}
    assert "access_token" not in response.text


def test_unknown_email_gets_exactly_the_same_answer(client: TestClient) -> None:
    """No user enumeration: the response can't tell "no account" from "bad password"."""
    unknown = login(client, "nobody@example.com", "demo1234")
    wrong_password = login(client, "hala@example.com", "wrong-password")

    assert unknown.status_code == wrong_password.status_code == 401
    assert unknown.json() == wrong_password.json()


def test_password_is_not_stripped(client: TestClient) -> None:
    assert login(client, "hala@example.com", " demo1234 ").status_code == 401


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"email": "hala@example.com"},
        {"email": "hala@example.com", "password": ""},
        {"email": "hala@example.com", "password": "x" * 129},
    ],
)
def test_malformed_login_body_is_422(client: TestClient, body: dict) -> None:
    assert client.post("/auth/login", json=body).status_code == 422


@pytest.mark.parametrize(
    "body", [{"password": "private-value"}, {"password": "private-value" * 12}]
)
def test_validation_does_not_echo_login_input(client: TestClient, body: dict) -> None:
    # A missing field can make the entire request body the invalid input.
    response = client.post("/auth/login", json=body)
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"][0] == "body"
    assert "private-value" not in response.text


def test_database_failure_is_503_not_401(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    def broken_lookup(email: str) -> UserRecord | None:
        raise ConnectionError(f"database paused for {email}")

    client.app.dependency_overrides[get_user_lookup] = lambda: broken_lookup

    response = login(client, "hala@example.com", "demo1234")

    assert response.status_code == 503
    assert response.json() == {"detail": UNAVAILABLE_MESSAGE}
    assert "ConnectionError" in caplog.text
    assert "hala@example.com" not in caplog.text


def test_auth_config_repr_hides_signing_key() -> None:
    assert TEST_CONFIG.secret_key not in repr(TEST_CONFIG)


# --- tokens on protected routes -----------------------------------------------------


def test_no_token_is_401(client: TestClient) -> None:
    response = client.get("/auth/me")

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_tampered_token_is_401(client: TestClient) -> None:
    token = login(client, "hala@example.com", "demo1234").json()["access_token"]
    # Change one character in the middle of the signature (the part after the last
    # dot). Not the very last character: its lowest bits are base64 padding that
    # decoders may ignore, so changing it could leave the signature bytes unchanged.
    position = len(token) - 10
    replacement = "A" if token[position] != "A" else "B"
    tampered = token[:position] + replacement + token[position + 1 :]

    assert client.get("/auth/me", headers=bearer(tampered)).status_code == 401


def test_expired_token_is_401(client: TestClient) -> None:
    user = TokenUser(user_id=1, customer_id=19, role="customer")
    expired = create_access_token(
        user,
        TEST_CONFIG.secret_key,
        TEST_CONFIG.token_lifetime,
        now=datetime.now(UTC) - timedelta(hours=2),
    )

    response = client.get("/auth/me", headers=bearer(expired))

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid or expired token"}


def test_token_signed_with_another_key_is_401(client: TestClient) -> None:
    user = TokenUser(user_id=4, customer_id=None, role="staff")
    forged = create_access_token(user, "attacker-key-long-enough-0123456789", timedelta(hours=1))

    assert client.get("/test/staff-only", headers=bearer(forged)).status_code == 401


def test_wrong_auth_scheme_is_401(client: TestClient) -> None:
    token = login(client, "hala@example.com", "demo1234").json()["access_token"]

    response = client.get("/auth/me", headers={"Authorization": f"Basic {token}"})

    assert response.status_code == 401


# --- staff-only guard ---------------------------------------------------------------


def test_customer_token_on_staff_route_is_403(client: TestClient) -> None:
    token = login(client, "hala@example.com", "demo1234").json()["access_token"]

    assert client.get("/test/staff-only", headers=bearer(token)).status_code == 403


def test_staff_token_on_staff_route_is_200(client: TestClient) -> None:
    token = login(client, "staff@example.com", "staff1234").json()["access_token"]

    response = client.get("/test/staff-only", headers=bearer(token))

    assert response.status_code == 200
    assert response.json() == {"ok": "yes"}
