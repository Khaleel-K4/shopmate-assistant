"""API tests for the rate limits (step 6.3): every limited endpoint answers 429.

Each test builds its own app with tiny limits, so a few requests reach them. Nothing real
runs: the agent, the staff answerer, the user lookup and the ticket writer are fakes.
"""

from collections.abc import Iterator
from datetime import timedelta

import httpx
import pytest
from fake_models import scripted
from fastapi import FastAPI
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage

from shopmate.agents.customer_agent import AgentReply
from shopmate.agents.staff_router import StaffReply
from shopmate.api.app import create_app
from shopmate.api.auth import get_user_lookup
from shopmate.api.chat import get_answer_function
from shopmate.api.staff_ask import get_staff_answerer
from shopmate.api.tickets import get_ticket_creator
from shopmate.auth.dependencies import AuthConfig, get_auth_config
from shopmate.auth.tokens import TokenUser, create_access_token
from shopmate.rate_limiter import RateLimiter, RateLimits
from shopmate.visitor_ip import VISITOR_IP_HEADER

TEST_CONFIG = AuthConfig(
    secret_key="unit-test-secret-key-at-least-32-chars",
    token_lifetime=timedelta(minutes=60),
)
CUSTOMER = TokenUser(user_id=1, customer_id=19, role="customer")
STAFF = TokenUser(user_id=4, customer_id=None, role="staff")
CHAT_BODY = {"message": "Hello", "conversation_id": "6f1c2a3b-0d4e-4f5a-9b8c-7d6e5f4a3b2c"}
# Our own UI, inside the same container, connects from here.
FROM_OUR_UI = ("127.0.0.1", 50000)


def tiny_limits(**changes: int) -> RateLimits:
    """2 per minute everywhere, lots of room otherwise; `changes` override one number."""
    numbers = {
        "ai_per_visitor_per_minute": 2,
        "ai_per_visitor_per_day": 1000,
        "ai_per_account_per_day": 1000,
        "model_calls_per_day": 1000,
        "light_per_visitor_per_minute": 2,
    }
    numbers.update(changes)
    return RateLimits(**numbers)


def auth_header(user: TokenUser) -> dict[str, str]:
    token = create_access_token(user, TEST_CONFIG.secret_key, TEST_CONFIG.token_lifetime)
    return {"Authorization": f"Bearer {token}"}


def fake_agent(message: str, user: TokenUser, conversation_id: str) -> AgentReply:
    return AgentReply(answer="Hi!", citations=[], tool_activity=[], answered=True)


def agent_with_two_model_calls(message: str, user: TokenUser, conversation_id: str) -> AgentReply:
    """Makes two (fake) model calls, which the budget must count."""
    model = scripted(AIMessage("first call"), AIMessage("second call"))
    model.invoke([HumanMessage(message)])
    model.invoke([HumanMessage(message)])
    return AgentReply(answer="Hi!", citations=[], tool_activity=[], answered=True)


def build_app(limits: RateLimits) -> FastAPI:
    app = create_app(load_models_on_startup=False, rate_limits=limits)
    app.dependency_overrides[get_auth_config] = lambda: TEST_CONFIG
    app.dependency_overrides[get_answer_function] = lambda: fake_agent
    app.dependency_overrides[get_staff_answerer] = lambda: (
        lambda question: StaffReply(route="other", answer="Not a data question.", data=None)
    )
    app.dependency_overrides[get_user_lookup] = lambda: lambda email: None
    app.dependency_overrides[get_ticket_creator] = lambda: (
        lambda customer_id, subject, message, order_id: 77
    )
    return app


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(build_app(tiny_limits())) as test_client:
        yield test_client


def assert_too_many_requests(
    response: httpx.Response, message_part: str = "Too many requests"
) -> None:
    assert response.status_code == 429
    assert message_part in response.json()["detail"]
    assert int(response.headers["Retry-After"]) >= 1


# --- each limited endpoint --------------------------------------------------------------


def test_chat_answers_429_after_the_limit(client: TestClient) -> None:
    headers = auth_header(CUSTOMER)
    for _ in range(2):
        assert client.post("/chat", json=CHAT_BODY, headers=headers).status_code == 200

    response = client.post("/chat", json=CHAT_BODY, headers=headers)

    assert_too_many_requests(response)
    # About a minute (the exact second is tested with a fake clock in test_rate_limiter.py).
    assert int(response.headers["Retry-After"]) <= 60


def test_staff_ask_answers_429_after_the_limit(client: TestClient) -> None:
    headers = auth_header(STAFF)
    for _ in range(2):
        response = client.post("/staff/ask", json={"question": "Hi"}, headers=headers)
        assert response.status_code == 200

    assert_too_many_requests(client.post("/staff/ask", json={"question": "Hi"}, headers=headers))


def test_invoice_upload_answers_429_and_bad_files_count_too(client: TestClient) -> None:
    headers = auth_header(STAFF)
    not_a_pdf = {"file": ("invoice.pdf", b"hello", "application/pdf")}
    for _ in range(2):
        response = client.post("/staff/invoices", files=not_a_pdf, headers=headers)
        assert response.status_code == 400

    assert_too_many_requests(client.post("/staff/invoices", files=not_a_pdf, headers=headers))


def test_login_answers_429_before_checking_the_password(client: TestClient) -> None:
    credentials = {"email": "nobody@example.com", "password": "wrong-password"}
    for _ in range(2):
        assert client.post("/auth/login", json=credentials).status_code == 401

    assert_too_many_requests(client.post("/auth/login", json=credentials))


def test_tickets_answer_429_after_the_limit(client: TestClient) -> None:
    headers = auth_header(CUSTOMER)
    for _ in range(2):
        response = client.post("/tickets", json={"message": "Help"}, headers=headers)
        assert response.status_code == 201

    assert_too_many_requests(client.post("/tickets", json={"message": "Help"}, headers=headers))


def test_health_is_never_limited(client: TestClient) -> None:
    for _ in range(20):
        assert client.get("/health").status_code == 200


def test_a_missing_token_is_still_401_when_over_the_limit(client: TestClient) -> None:
    headers = auth_header(CUSTOMER)
    for _ in range(3):
        client.post("/chat", json=CHAT_BODY, headers=headers)

    assert client.post("/chat", json=CHAT_BODY).status_code == 401


# --- the daily budget -------------------------------------------------------------------


def test_the_budget_counts_the_model_calls_a_request_made() -> None:
    app = build_app(tiny_limits(ai_per_visitor_per_minute=100, model_calls_per_day=2))
    app.dependency_overrides[get_answer_function] = lambda: agent_with_two_model_calls
    limiter: RateLimiter = app.state.rate_limiter

    with TestClient(app) as client:
        headers = auth_header(CUSTOMER)
        assert client.post("/chat", json=CHAT_BODY, headers=headers).status_code == 200
        assert limiter.model_calls_today() == 2

        response = client.post("/chat", json=CHAT_BODY, headers=headers)

    assert_too_many_requests(response, "AI budget for today is used up")


def test_model_calls_of_a_failed_request_still_count() -> None:
    def calls_then_fails(message: str, user: TokenUser, conversation_id: str) -> AgentReply:
        agent_with_two_model_calls(message, user, conversation_id)
        raise TimeoutError("the third call timed out")

    app = build_app(tiny_limits(ai_per_visitor_per_minute=100))
    app.dependency_overrides[get_answer_function] = lambda: calls_then_fails

    with TestClient(app) as client:
        response = client.post("/chat", json=CHAT_BODY, headers=auth_header(CUSTOMER))

    assert response.status_code == 503
    assert app.state.rate_limiter.model_calls_today() == 2


# --- who the visitor is -----------------------------------------------------------------


def test_our_ui_can_say_which_visitor_a_request_is_for() -> None:
    with TestClient(build_app(tiny_limits()), client=FROM_OUR_UI) as client:
        headers = auth_header(CUSTOMER)
        visitor_a = {**headers, VISITOR_IP_HEADER: "203.0.113.7"}
        visitor_b = {**headers, VISITOR_IP_HEADER: "198.51.100.4"}
        for _ in range(2):
            client.post("/chat", json=CHAT_BODY, headers=visitor_a)

        assert client.post("/chat", json=CHAT_BODY, headers=visitor_a).status_code == 429
        assert client.post("/chat", json=CHAT_BODY, headers=visitor_b).status_code == 200


def test_the_visitor_header_is_ignored_from_anywhere_else(client: TestClient) -> None:
    # The default test client connects from "testclient", i.e. not from our own UI: a new
    # made-up address on every request must NOT give a fresh allowance.
    headers = auth_header(CUSTOMER)
    for number in range(2):
        client.post(
            "/chat", json=CHAT_BODY, headers={**headers, VISITOR_IP_HEADER: f"10.0.0.{number}"}
        )

    response = client.post(
        "/chat", json=CHAT_BODY, headers={**headers, VISITOR_IP_HEADER: "10.0.0.99"}
    )

    assert response.status_code == 429


def test_a_visitor_header_that_is_not_an_address_is_ignored() -> None:
    with TestClient(build_app(tiny_limits()), client=FROM_OUR_UI) as client:
        headers = {**auth_header(CUSTOMER), VISITOR_IP_HEADER: "not-an-address"}
        for _ in range(2):
            client.post("/chat", json=CHAT_BODY, headers=headers)

        # Counted under the connection (127.0.0.1), so another junk value doesn't help.
        junk = {**auth_header(CUSTOMER), VISITOR_IP_HEADER: "also junk"}
        assert client.post("/chat", json=CHAT_BODY, headers=junk).status_code == 429


def test_each_app_has_its_own_counts() -> None:
    first = build_app(tiny_limits())
    second = build_app(tiny_limits())

    assert first.state.rate_limiter is not second.state.rate_limiter
