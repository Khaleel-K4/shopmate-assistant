"""What the Streamlit UI uses to talk to the API (login, chat, tickets).

The UI talks to the backend over HTTP. Keeping this client separate from ui/app.py
lets us test it without running Streamlit or importing database and RAG code.
"""

from dataclasses import dataclass, field
from typing import Any

import httpx

from shopmate.visitor_ip import VISITOR_IP_HEADER

DEFAULT_API_URL = "http://localhost:8000"

# Longer than the backend's worst case (3 LLM attempts x 30 s + backoff), so the UI
# shows the backend's own error instead of giving up first.
REQUEST_TIMEOUT_SECONDS = 120.0

CHAT_VALIDATION_MESSAGE = "Please type a question (at most 1000 characters)."
LOGIN_VALIDATION_MESSAGE = "Please enter your email and password."
SESSION_EXPIRED_MESSAGE = "Your session has expired. Please log in again."


class BackendError(Exception):
    """The API couldn't be reached or refused the request. The message is user-facing."""


class SessionExpiredError(BackendError):
    """The API no longer accepts our token (expired or invalid). The UI must log in again."""


@dataclass(frozen=True)
class LoginResult:
    access_token: str = field(repr=False)
    role: str  # "customer" or "staff"
    expires_in: int  # seconds


@dataclass(frozen=True)
class ChatReply:
    answer: str
    citations: list[str]
    answered: bool
    tool_activity: list[str]  # e.g. ["Checked order #1099"]


def login(
    email: str,
    password: str,
    api_url: str = DEFAULT_API_URL,
    client: httpx.Client | None = None,
    visitor_ip: str | None = None,
) -> LoginResult:
    """POST the credentials to /auth/login and return the access token.

    A wrong email or password raises BackendError with the API's own message
    ("Invalid email or password"), which is safe to show as is.
    """
    response = post_json(
        "/auth/login",
        {"email": email, "password": password},
        api_url,
        client,
        headers=visitor_header(visitor_ip),
    )
    if response.status_code != 200:
        raise BackendError(error_detail(response, LOGIN_VALIDATION_MESSAGE))

    body = response.json()
    return LoginResult(body["access_token"], body["role"], body["expires_in"])


def send_chat_message(
    message: str,
    token: str,
    conversation_id: str,
    api_url: str = DEFAULT_API_URL,
    client: httpx.Client | None = None,
    visitor_ip: str | None = None,
) -> ChatReply:
    """POST the message to /chat as the logged-in user and return the reply.

    `conversation_id` (a UUID) says which of the user's conversations this message
    continues, so the assistant remembers what was said before.
    `client` is only passed by tests (with a fake transport); normally a short-lived
    client is created for the request.
    """
    headers = {"Authorization": f"Bearer {token}", **visitor_header(visitor_ip)}
    payload = {"message": message, "conversation_id": conversation_id}
    response = post_json("/chat", payload, api_url, client, headers)

    if response.status_code == 401:
        # Tokens live 60 minutes. A 401 here means "log in again", not "try again".
        raise SessionExpiredError(SESSION_EXPIRED_MESSAGE)
    if response.status_code != 200:
        raise BackendError(error_detail(response, CHAT_VALIDATION_MESSAGE))

    body = response.json()
    return ChatReply(body["answer"], body["citations"], body["answered"], body["tool_activity"])


def open_ticket(
    message: str,
    token: str,
    api_url: str = DEFAULT_API_URL,
    client: httpx.Client | None = None,
    visitor_ip: str | None = None,
) -> int:
    """POST /tickets for the logged-in customer and return the new ticket's number.

    Called when the customer clicks "Open a support ticket" under a reply the
    assistant wasn't sure about. `message` is the question it couldn't answer.
    """
    headers = {"Authorization": f"Bearer {token}", **visitor_header(visitor_ip)}
    response = post_json("/tickets", {"message": message}, api_url, client, headers)

    if response.status_code == 401:
        raise SessionExpiredError(SESSION_EXPIRED_MESSAGE)
    if response.status_code != 201:
        raise BackendError(error_detail(response, CHAT_VALIDATION_MESSAGE))
    return response.json()["ticket_id"]


def visitor_header(visitor_ip: str | None) -> dict[str, str]:
    """The header that tells the API who the visitor is, for its rate limits (step 6.3).

    Empty when the UI doesn't know (on localhost): the API then counts the connection.
    """
    return {VISITOR_IP_HEADER: visitor_ip} if visitor_ip else {}


def post_json(
    path: str,
    payload: dict[str, Any],
    api_url: str,
    client: httpx.Client | None,
    headers: dict[str, str],
) -> httpx.Response:
    """Send one POST and turn network failures into user-facing BackendErrors.

    Any HTTP response (including 4xx/5xx) is returned for the caller to interpret.
    """
    try:
        if client is None:
            with httpx.Client(base_url=api_url, timeout=REQUEST_TIMEOUT_SECONDS) as own_client:
                return own_client.post(path, json=payload, headers=headers)
        return client.post(path, json=payload, headers=headers)
    except httpx.TimeoutException:
        raise BackendError("The assistant took too long to answer. Please try again.") from None
    except httpx.TransportError:
        raise BackendError(f"Can't reach the ShopMate API at {api_url}. Is it running?") from None


def error_detail(response: httpx.Response, validation_message: str) -> str:
    """Turn an error response into a short message for the user.

    Our own errors carry a plain-text detail written for users, so it is shown as is.
    FastAPI's automatic 422 carries a *list* of pydantic errors meant for developers,
    so it is replaced by `validation_message`.
    """
    try:
        detail = response.json().get("detail")
    except ValueError:
        detail = None
    if isinstance(detail, str):
        return detail
    if response.status_code == 422:
        return validation_message
    return f"Something went wrong (HTTP {response.status_code}). Please try again."
