"""POST /auth/login (email + password -> JWT) and GET /auth/me (who am I?)."""

import logging
from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from shopmate.api.limits import RequestLimits, get_request_limits
from shopmate.api.schemas import LoginRequest, LoginResponse, MeResponse
from shopmate.auth.dependencies import (
    WWW_AUTHENTICATE,
    AuthConfig,
    get_auth_config,
    get_current_user,
)
from shopmate.auth.passwords import dummy_password_hash, verify_password
from shopmate.auth.tokens import TokenUser, create_access_token
from shopmate.db.connection import get_connection
from shopmate.db.users import UserRecord, get_user_by_email

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])

UserLookup = Callable[[str], UserRecord | None]

# One message for "no such email" and "wrong password", so the login form can't be
# used to find out which emails have accounts.
LOGIN_FAILED_MESSAGE = "Invalid email or password"
UNAVAILABLE_MESSAGE = "Login is temporarily unavailable. Please try again in a minute."


def find_user_by_email(email: str) -> UserRecord | None:
    """Look the user up in the real database (one short-lived connection)."""
    with get_connection() as conn:
        return get_user_by_email(conn, email)


def get_user_lookup() -> UserLookup:
    """FastAPI dependency: how users are found. Tests replace it with a dict lookup."""
    return find_user_by_email


@router.post("/login")
def login(
    request: LoginRequest,
    find_user: Annotated[UserLookup, Depends(get_user_lookup)],
    config: Annotated[AuthConfig, Depends(get_auth_config)],
    limits: Annotated[RequestLimits, Depends(get_request_limits)],
) -> LoginResponse:
    """Check email + password and return a signed access token.

    Send the token back on every later request as `Authorization: Bearer <token>`.
    """
    # Before the database and the (slow on purpose) password check: a flood of logins
    # gets 429 instead of tying up the server.
    limits.light_request()
    try:
        user = find_user(request.email)
    except Exception as error:
        # A paused database must not look like "wrong password" (401) to the user.
        logger.error("Looking up a user for login failed (%s)", type(error).__name__)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, UNAVAILABLE_MESSAGE) from None

    # Always run one (slow) hash check, even for an unknown email, so both failure
    # cases take the same time. See dummy_password_hash() for why.
    stored_hash = user.password_hash if user is not None else dummy_password_hash()
    password_ok = verify_password(request.password, stored_hash)
    if user is None or not password_ok:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, LOGIN_FAILED_MESSAGE, headers=WWW_AUTHENTICATE
        )

    token_user = TokenUser(user_id=user.id, customer_id=user.customer_id, role=user.role)
    token = create_access_token(token_user, config.secret_key, config.token_lifetime)
    return LoginResponse(
        access_token=token,
        expires_in=int(config.token_lifetime.total_seconds()),
        role=user.role,
    )


@router.get("/me")
def me(user: Annotated[TokenUser, Depends(get_current_user)]) -> MeResponse:
    """Return who the token belongs to. The UI uses it to check a saved token."""
    return MeResponse(user_id=user.user_id, customer_id=user.customer_id, role=user.role)
