"""API tests for POST /tickets (the "Open a support ticket" button). No database:
tickets go to an in-memory list. Real tokens, signed with a test key.
"""

from collections.abc import Iterator
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from shopmate.agents.customer_agent import AgentReply
from shopmate.api.app import create_app
from shopmate.api.chat import get_answer_function
from shopmate.api.tickets import CHAT_TICKET_SUBJECT, UNAVAILABLE_MESSAGE, get_ticket_creator
from shopmate.auth.dependencies import AuthConfig, get_auth_config
from shopmate.auth.tokens import TokenUser, create_access_token

TEST_CONFIG = AuthConfig(
    secret_key="unit-test-secret-key-at-least-32-chars",
    token_lifetime=timedelta(minutes=60),
)
HALA = TokenUser(user_id=1, customer_id=19, role="customer")
STAFF = TokenUser(user_id=4, customer_id=None, role="staff")
HALAS_ORDER = 1099


def auth_header(user: TokenUser) -> dict[str, str]:
    token = create_access_token(user, TEST_CONFIG.secret_key, TEST_CONFIG.token_lifetime)
    return {"Authorization": f"Bearer {token}"}


class FakeTickets:
    """Stores tickets in a list; only order 1099 (Hala's) can be referenced."""

    def __init__(self) -> None:
        self.created: list[tuple] = []

    def create(
        self, customer_id: int, subject: str, message: str, order_id: int | None
    ) -> int | None:
        if order_id is not None and (customer_id, order_id) != (19, HALAS_ORDER):
            return None
        self.created.append((customer_id, subject, message, order_id))
        return 700 + len(self.created)


@pytest.fixture
def tickets() -> FakeTickets:
    return FakeTickets()


@pytest.fixture
def client(tickets: FakeTickets) -> Iterator[TestClient]:
    app = create_app(load_models_on_startup=False)
    app.dependency_overrides[get_auth_config] = lambda: TEST_CONFIG
    app.dependency_overrides[get_ticket_creator] = lambda: tickets.create
    with TestClient(app) as test_client:
        test_client.headers.update(auth_header(HALA))
        yield test_client


def test_ticket_is_created_for_the_token_customer(client: TestClient, tickets: FakeTickets) -> None:
    response = client.post("/tickets", json={"message": "Do you have gift cards?"})

    assert response.status_code == 201
    assert response.json() == {"ticket_id": 701}
    assert tickets.created == [(19, CHAT_TICKET_SUBJECT, "Do you have gift cards?", None)]


def test_body_cannot_choose_the_customer(client: TestClient, tickets: FakeTickets) -> None:
    """A customer_id in the body is not even a field: it's ignored, the token decides."""
    client.post("/tickets", json={"message": "Help", "customer_id": 30})

    assert tickets.created[0][0] == 19


def test_ticket_about_own_order(client: TestClient, tickets: FakeTickets) -> None:
    response = client.post("/tickets", json={"message": "Late", "order_id": HALAS_ORDER})

    assert response.status_code == 201
    assert tickets.created[0][3] == HALAS_ORDER


def test_ticket_about_someone_elses_order_is_404_and_creates_nothing(
    client: TestClient, tickets: FakeTickets
) -> None:
    response = client.post("/tickets", json={"message": "Refund please", "order_id": 1049})

    assert response.status_code == 404
    assert response.json() == {"detail": "No order #1049 was found on your account."}
    assert tickets.created == []


def test_no_token_is_401(client: TestClient, tickets: FakeTickets) -> None:
    client.headers.pop("Authorization")

    assert client.post("/tickets", json={"message": "Help"}).status_code == 401
    assert tickets.created == []


def test_staff_token_is_403(client: TestClient, tickets: FakeTickets) -> None:
    client.headers.update(auth_header(STAFF))

    assert client.post("/tickets", json={"message": "Help"}).status_code == 403
    assert tickets.created == []


@pytest.mark.parametrize("body", [{}, {"message": ""}, {"message": "x" * 1001}])
def test_bad_body_is_422(client: TestClient, body: dict) -> None:
    assert client.post("/tickets", json=body).status_code == 422


def test_database_failure_is_503(client: TestClient) -> None:
    def broken(*args: object) -> int:
        raise ConnectionError("database paused")

    client.app.dependency_overrides[get_ticket_creator] = lambda: broken

    response = client.post("/tickets", json={"message": "Help"})

    assert response.status_code == 503
    assert response.json() == {"detail": UNAVAILABLE_MESSAGE}


def test_an_unsure_chat_reply_creates_no_ticket_by_itself(
    client: TestClient, tickets: FakeTickets
) -> None:
    """The "no" path: the assistant only OFFERS a ticket; nothing happens without the click."""
    client.app.dependency_overrides[get_answer_function] = lambda: (
        lambda message, user, conversation_id: AgentReply("I'm not sure.", [], [], answered=False)
    )

    response = client.post(
        "/chat",
        json={
            "message": "Do you have gift cards?",
            "conversation_id": "6f1c2a3b-0d4e-4f5a-9b8c-7d6e5f4a3b2c",
        },
    )

    assert response.json()["answered"] is False
    assert tickets.created == []
