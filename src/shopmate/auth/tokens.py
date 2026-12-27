"""JWT access tokens: create them at login, check them on every request.

A JWT is three base64 parts: header.payload.signature. The payload is readable by
anyone (it is NOT encrypted), but the signature is an HMAC-SHA256 of header + payload
made with our secret key. Changing even one character of the payload (say,
customer_id 7 -> 8) makes the signature wrong, and decoding fails. That's why the
API can trust `customer_id` from the token without asking the database.

Claims we put in the payload:
    sub          the user id (a string, as the JWT standard says)
    customer_id  the customer row this login belongs to (null for staff)
    role         "customer" or "staff"
    iat / exp    issued-at and expiry, as Unix timestamps
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt

from shopmate.db.users import Role

# HMAC with SHA-256: one shared secret signs and verifies. Fine for one backend that
# both issues and checks the tokens (RS256 key pairs are for when other services
# must verify tokens without being able to create them).
ALGORITHM = "HS256"

ROLES: tuple[Role, ...] = ("customer", "staff")


@dataclass(frozen=True)
class TokenUser:
    """Who is calling, as proven by a valid token."""

    user_id: int
    customer_id: int | None
    role: Role


class InvalidTokenError(Exception):
    """The token is missing a part, tampered with, expired, or otherwise unusable."""


def create_access_token(
    user: TokenUser,
    secret_key: str,
    expires_in: timedelta,
    now: datetime | None = None,
) -> str:
    """Sign a token for `user` that stops working after `expires_in`.

    `now` exists for tests (to make an already-expired token); the app leaves it out.
    """
    issued_at = now or datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": str(user.user_id),
        "customer_id": user.customer_id,
        "role": user.role,
        "iat": issued_at,
        "exp": issued_at + expires_in,
    }
    return jwt.encode(payload, secret_key, algorithm=ALGORITHM)


def decode_access_token(token: str, secret_key: str) -> TokenUser:
    """Check the token's signature and expiry, then return who it belongs to.

    `algorithms=[ALGORITHM]` is a security setting, not a formality: without a fixed
    list, a forged token could say {"alg": "none"} (no signature at all) and be accepted.
    Raises InvalidTokenError for anything wrong; callers never see PyJWT's exceptions.
    """
    try:
        payload = jwt.decode(
            token,
            secret_key,
            algorithms=[ALGORITHM],
            options={"require": ["sub", "role", "iat", "exp"]},
        )
    except jwt.PyJWTError as error:
        # Covers a bad signature, an expired token, a missing claim, and garbage input.
        raise InvalidTokenError(str(error)) from error

    return token_user_from_payload(payload)


def token_user_from_payload(payload: dict[str, Any]) -> TokenUser:
    """Turn verified claims into a TokenUser, rejecting shapes we never create.

    The signature already proves we made this token, so these checks only fail if a
    bug ever signs a bad payload. Failing loudly beats guessing a role.
    """
    role = payload["role"]
    customer_id = payload.get("customer_id")
    if role not in ROLES:
        raise InvalidTokenError(f"Unknown role: {role!r}")
    if role == "customer" and not isinstance(customer_id, int):
        raise InvalidTokenError("A customer token must carry an integer customer_id")
    if role == "staff" and customer_id is not None:
        raise InvalidTokenError("A staff token must not carry a customer_id")
    try:
        user_id = int(payload["sub"])
    except ValueError as error:
        raise InvalidTokenError("The token's subject is not a user id") from error

    return TokenUser(user_id=user_id, customer_id=customer_id, role=role)
