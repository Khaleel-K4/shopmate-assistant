"""Tests for creating and checking JWT access tokens."""

import base64
import json
from datetime import UTC, datetime, timedelta

import jwt
import pytest

from shopmate.auth.tokens import (
    InvalidTokenError,
    TokenUser,
    create_access_token,
    decode_access_token,
)

SECRET = "test-secret-key-that-is-long-enough-123"
CUSTOMER = TokenUser(user_id=1, customer_id=19, role="customer")
STAFF = TokenUser(user_id=4, customer_id=None, role="staff")


def make_token(user: TokenUser = CUSTOMER, **kwargs: object) -> str:
    return create_access_token(user, SECRET, timedelta(minutes=60), **kwargs)


def b64url(data: bytes) -> str:
    """JWT parts are base64url without '=' padding."""
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


@pytest.mark.parametrize("user", [CUSTOMER, STAFF])
def test_round_trip_returns_the_same_user(user: TokenUser) -> None:
    assert decode_access_token(make_token(user), SECRET) == user


def test_payload_carries_the_planned_claims() -> None:
    payload = jwt.decode(make_token(), SECRET, algorithms=["HS256"])

    assert payload["sub"] == "1"
    assert payload["customer_id"] == 19
    assert payload["role"] == "customer"
    assert payload["exp"] - payload["iat"] == 60 * 60


def test_expired_token_is_rejected() -> None:
    two_hours_ago = datetime.now(UTC) - timedelta(hours=2)
    token = make_token(now=two_hours_ago)  # valid for 60 min -> expired an hour ago

    with pytest.raises(InvalidTokenError):
        decode_access_token(token, SECRET)


def test_token_signed_with_another_key_is_rejected() -> None:
    forged = create_access_token(
        CUSTOMER, "attacker-key-also-long-enough-12345", timedelta(hours=1)
    )

    with pytest.raises(InvalidTokenError):
        decode_access_token(forged, SECRET)


def test_changed_payload_breaks_the_signature() -> None:
    """The real attack: keep the signature, edit customer_id 19 -> 20 in the payload."""
    header, payload, signature = make_token().split(".")
    claims = json.loads(base64.urlsafe_b64decode(payload + "=="))
    claims["customer_id"] = 20
    tampered = ".".join([header, b64url(json.dumps(claims).encode()), signature])

    with pytest.raises(InvalidTokenError):
        decode_access_token(tampered, SECRET)


def test_unsigned_alg_none_token_is_rejected() -> None:
    """A token that claims to need no signature must never be accepted."""
    header = b64url(json.dumps({"alg": "none", "typ": "JWT"}).encode())
    claims = {"sub": "1", "customer_id": 20, "role": "staff", "iat": 0, "exp": 9999999999}
    unsigned = f"{header}.{b64url(json.dumps(claims).encode())}."

    with pytest.raises(InvalidTokenError):
        decode_access_token(unsigned, SECRET)


@pytest.mark.parametrize("garbage", ["", "not-a-token", "a.b.c"])
def test_garbage_is_rejected(garbage: str) -> None:
    with pytest.raises(InvalidTokenError):
        decode_access_token(garbage, SECRET)


def test_token_without_expiry_is_rejected() -> None:
    no_exp = jwt.encode({"sub": "1", "customer_id": 19, "role": "customer", "iat": 0}, SECRET)

    with pytest.raises(InvalidTokenError):
        decode_access_token(no_exp, SECRET)


@pytest.mark.parametrize(
    "claims",
    [
        {"role": "admin", "customer_id": None},  # a role we never issue
        {"role": "customer", "customer_id": None},  # customer without a customer row
        {"role": "staff", "customer_id": 19},  # staff pretending to be a customer
    ],
)
def test_correctly_signed_but_impossible_claims_are_rejected(claims: dict) -> None:
    now = datetime.now(UTC)
    payload = {"sub": "1", "iat": now, "exp": now + timedelta(hours=1), **claims}
    token = jwt.encode(payload, SECRET, algorithm="HS256")

    with pytest.raises(InvalidTokenError):
        decode_access_token(token, SECRET)
