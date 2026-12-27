"""API tests for /health and /chat with the agent mocked: no DB, no model, no LLM.

Real tokens are signed with a test key (no login call needed), so these tests go
through the real auth dependencies, exactly like a request from the UI would.
"""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import Mock

import pytest
from fake_langfuse import install_fake_tracing
from fastapi.testclient import TestClient

from shopmate.agents.customer_agent import AgentReply
from shopmate.api.app import create_app
from shopmate.api.chat import UNAVAILABLE_MESSAGE, get_answer_function
from shopmate.api.schemas import MAX_MESSAGE_CHARS
from shopmate.auth.dependencies import AuthConfig, get_auth_config
from shopmate.auth.tokens import TokenUser, create_access_token
from shopmate.db.orders import OrderDetails, OrderSummary
from shopmate.tools.customer_tools import real_backend

TEST_CONFIG = AuthConfig(
    secret_key="unit-test-secret-key-at-least-32-chars",
    token_lifetime=timedelta(minutes=60),
)
CUSTOMER = TokenUser(user_id=1, customer_id=19, role="customer")
STAFF = TokenUser(user_id=4, customer_id=None, role="staff")
CONVERSATION = "6f1c2a3b-0d4e-4f5a-9b8c-7d6e5f4a3b2c"


def auth_header(user: TokenUser, now: datetime | None = None) -> dict[str, str]:
    token = create_access_token(user, TEST_CONFIG.secret_key, TEST_CONFIG.token_lifetime, now=now)
    return {"Authorization": f"Bearer {token}"}


def body(message: str = "Hello", conversation_id: str = CONVERSATION) -> dict[str, str]:
    return {"message": message, "conversation_id": conversation_id}


class FakeAgent:
    """Stands in for the real agent and records who asked what."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, TokenUser, str]] = []

    def answer(self, message: str, user: TokenUser, conversation_id: str) -> AgentReply:
        self.calls.append((message, user, conversation_id))
        return AgentReply(
            answer=f"You asked: {message} You have 14 days [returns.md].",
            citations=["returns.md"],
            tool_activity=["Searched the store policies for: return window"],
            answered=True,
        )


def broken_answer(message: str, user: TokenUser, conversation_id: str) -> AgentReply:
    raise TimeoutError("the LLM did not answer")


@pytest.fixture
def agent() -> FakeAgent:
    return FakeAgent()


@pytest.fixture
def client(agent: FakeAgent) -> Iterator[TestClient]:
    app = create_app(load_models_on_startup=False)
    app.dependency_overrides[get_answer_function] = lambda: agent.answer
    app.dependency_overrides[get_auth_config] = lambda: TEST_CONFIG
    with TestClient(app) as test_client:
        # Logged in as a customer by default; the auth tests below override this.
        test_client.headers.update(auth_header(CUSTOMER))
        yield test_client


def test_a_chat_message_is_traced_as_the_token_user_in_its_conversation(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    tracing = install_fake_tracing(monkeypatch)

    response = client.post("/chat", json=body("Can I return earbuds?"))

    assert response.status_code == 200
    # The numeric user id from the token (never an email); the conversation = the session.
    assert tracing.attributes == [
        {"user_id": str(CUSTOMER.user_id), "session_id": CONVERSATION, "trace_name": "chat"}
    ]
    assert tracing.client.started[0]["input"] == "Can I return earbuds?"
    assert tracing.client.span.updates == [{"output": response.json()["answer"]}]


def test_order_views_are_scoped_to_signed_in_customer(client: TestClient) -> None:
    store = Mock(spec=real_backend())
    client.app.dependency_overrides[real_backend] = lambda: store
    now = datetime.now(UTC)
    amount = Decimal("12.340")
    store.list_orders.return_value = [OrderSummary(42, "shipped", amount, now)]
    store.find_order.return_value = OrderDetails(42, "shipped", "card", "Amman", amount, now, ())
    assert client.get("/orders?customer_id=99").json()[0]["order_id"] == 42
    store.list_orders.assert_called_once_with(19, 10)
    assert client.get("/orders/42?customer_id=99").json()["total_jod"] == "12.340"
    store.find_order.assert_called_once_with(19, 42)
    store.find_order.return_value = None
    assert client.get("/orders/43").status_code == 404
    assert client.get("/orders/0").status_code == 422


@pytest.mark.parametrize("url", ["/orders", "/orders/42"])
def test_order_views_require_customer_token(client: TestClient, url: str) -> None:
    client.headers.clear()
    assert client.get(url).status_code == 401
    assert client.get(url, headers=auth_header(STAFF)).status_code == 403


def test_health(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_chat_returns_answer_citations_and_tool_activity(client: TestClient) -> None:
    response = client.post("/chat", json=body("  How long can I return?  "))

    assert response.status_code == 200
    assert response.json() == {
        # Surrounding spaces were stripped before the agent saw the message.
        "answer": "You asked: How long can I return? You have 14 days [returns.md].",
        "citations": ["returns.md"],
        "answered": True,
        "tool_activity": ["Searched the store policies for: return window"],
    }


def test_agent_gets_the_user_from_the_token_and_the_conversation_id(
    client: TestClient, agent: FakeAgent
) -> None:
    client.post("/chat", json=body("Where is my order?"))

    assert agent.calls == [("Where is my order?", CUSTOMER, CONVERSATION)]


def test_body_cannot_choose_who_is_asking(client: TestClient, agent: FakeAgent) -> None:
    """Extra identity fields in the body are ignored; the token decides."""
    client.post("/chat", json={**body(), "customer_id": 30, "user_id": 2})

    assert agent.calls[0][1] == CUSTOMER


@pytest.mark.parametrize("message", ["", "   ", "x" * (MAX_MESSAGE_CHARS + 1)])
def test_empty_or_too_long_message_is_rejected(client: TestClient, message: str) -> None:
    assert client.post("/chat", json=body(message)).status_code == 422


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"message": "Hello"},  # conversation_id is required
        {"conversation_id": CONVERSATION},
        {"message": "Hello", "conversation_id": "not-a-uuid"},
        {"message": "Hello", "conversation_id": f"user-2:{CONVERSATION}"},
    ],
)
def test_bad_body_is_rejected(client: TestClient, agent: FakeAgent, payload: dict) -> None:
    assert client.post("/chat", json=payload).status_code == 422
    assert agent.calls == []


def test_agent_failure_becomes_a_friendly_503(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    client.app.dependency_overrides[get_answer_function] = lambda: broken_answer

    response = client.post("/chat", json=body())

    assert response.status_code == 503
    assert response.json() == {"detail": UNAVAILABLE_MESSAGE}
    assert "LLM" not in response.text
    assert "TimeoutError" in caplog.text
    assert "the LLM did not answer" not in caplog.text


# --- who may call /chat --------------------------------------------------------------


def test_chat_without_token_is_401(client: TestClient) -> None:
    client.headers.pop("Authorization")

    response = client.post("/chat", json=body())

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_chat_with_expired_token_is_401(client: TestClient) -> None:
    two_hours_ago = datetime.now(UTC) - timedelta(hours=2)
    client.headers.update(auth_header(CUSTOMER, now=two_hours_ago))

    assert client.post("/chat", json=body()).status_code == 401


def test_chat_with_staff_token_is_403(client: TestClient) -> None:
    client.headers.update(auth_header(STAFF))

    response = client.post("/chat", json=body())

    assert response.status_code == 403
    assert response.json() == {"detail": "Customers only"}


def test_refused_requests_never_reach_the_agent(client: TestClient, agent: FakeAgent) -> None:
    """Auth runs before any LLM call, so an anonymous caller costs us no quota."""
    client.headers.pop("Authorization")

    client.post("/chat", json=body())

    assert agent.calls == []
