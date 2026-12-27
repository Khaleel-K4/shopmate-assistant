"""FastAPI dependencies that turn the Authorization header into a known user.

Usage in a router:
    def my_endpoint(user: Annotated[TokenUser, Depends(get_current_user)]): ...
    def staff_endpoint(user: Annotated[TokenUser, Depends(require_staff)]): ...

Architecture rule 2: identity comes from here (the signed token), never from the
request body or the model's output. Rule 3: staff endpoints use `require_staff`.
"""

from dataclasses import dataclass, field
from datetime import timedelta
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from shopmate.auth.tokens import InvalidTokenError, TokenUser, decode_access_token
from shopmate.config import get_settings

# auto_error=False: a missing header gives us None instead of FastAPI's own error,
# so every "not logged in" case returns the same 401 below.
# It also adds the "Authorize" button to Swagger UI, where you paste a token.
bearer_scheme = HTTPBearer(auto_error=False)

# The standard header that tells clients *how* to authenticate after a 401.
WWW_AUTHENTICATE = {"WWW-Authenticate": "Bearer"}


@dataclass(frozen=True)
class AuthConfig:
    """The two auth settings, as one dependency that tests can replace."""

    secret_key: str = field(repr=False)
    token_lifetime: timedelta


def get_auth_config() -> AuthConfig:
    """FastAPI dependency: the JWT settings from the environment."""
    settings = get_settings()
    return AuthConfig(
        secret_key=settings.jwt_secret_key.get_secret_value(),
        token_lifetime=timedelta(minutes=settings.jwt_expire_minutes),
    )


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    config: Annotated[AuthConfig, Depends(get_auth_config)],
) -> TokenUser:
    """Return the logged-in user, or answer 401.

    The response doesn't say *why* a token was rejected (expired? tampered?), so it
    gives an attacker nothing to learn from. Clients just log in again.
    """
    if credentials is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not logged in", headers=WWW_AUTHENTICATE)
    try:
        return decode_access_token(credentials.credentials, config.secret_key)
    except InvalidTokenError:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Invalid or expired token",
            headers=WWW_AUTHENTICATE,
        ) from None


def require_staff(user: Annotated[TokenUser, Depends(get_current_user)]) -> TokenUser:
    """Like get_current_user, but only staff get through. Customers get 403.

    401 = "we don't know who you are"; 403 = "we know, and you're not allowed".
    """
    if user.role != "staff":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Staff only")
    return user


def require_customer(user: Annotated[TokenUser, Depends(get_current_user)]) -> TokenUser:
    """Like get_current_user, but only customers get through. Staff get 403.

    The customer chat's tools look up "my orders" by the token's customer_id, which
    staff don't have. Refusing staff here means no tool ever has to handle a missing
    customer_id.
    """
    if user.role != "customer":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Customers only")
    return user
