"""API tests for POST /staff/ask. No database, no LLM: the answerer is a fake.
Real tokens, signed with a test key.
"""

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient

from shopmate.agents.sql_flow import DataAnswer, ModelUnavailableError
from shopmate.agents.staff_router import OTHER_REPLY_EN, StaffReply
from shopmate.analytics.chart_spec import TABLE_ONLY, ChartSpec
from shopmate.api.app import create_app
from shopmate.api.schemas import MAX_MESSAGE_CHARS
from shopmate.api.staff_ask import UNAVAILABLE_MESSAGE, get_staff_answerer, json_cell
from shopmate.auth.dependencies import AuthConfig, get_auth_config
from shopmate.auth.tokens import TokenUser, create_access_token

TEST_CONFIG = AuthConfig(
    secret_key="unit-test-secret-key-at-least-32-chars",
    token_lifetime=timedelta(minutes=60),
)
STAFF = TokenUser(user_id=4, customer_id=None, role="staff")
CUSTOMER = TokenUser(user_id=1, customer_id=19, role="customer")

REVENUE_BY_CATEGORY = DataAnswer(
    status="answered",
    answer="Phones bring in the most revenue.",
    sql="SELECT category, revenue_jod FROM analytics.order_items LIMIT 200",
    columns=("category", "revenue_jod"),
    rows=(("phones", Decimal("12500.500")), ("laptops", Decimal("9800.000"))),
    chart=ChartSpec(kind="bar", x="category", y="revenue_jod"),
    attempts=2,
    errors=('PostgreSQL returned an error: column "revenue" does not exist',),
)


def auth_header(user: TokenUser) -> dict[str, str]:
    token = create_access_token(user, TEST_CONFIG.secret_key, TEST_CONFIG.token_lifetime)
    return {"Authorization": f"Bearer {token}"}


class FakeAnswerer:
    """Records each question and returns a canned reply, or raises a canned error."""

    def __init__(self) -> None:
        self.questions: list[str] = []
        self.error: Exception | None = None
        self.reply = StaffReply(
            route="data_question", answer=REVENUE_BY_CATEGORY.answer, data=REVENUE_BY_CATEGORY
        )

    def __call__(self, question: str) -> StaffReply:
        self.questions.append(question)
        if self.error is not None:
            raise self.error
        return self.reply


@pytest.fixture
def answerer() -> FakeAnswerer:
    return FakeAnswerer()


@pytest.fixture
def client(answerer: FakeAnswerer) -> Iterator[TestClient]:
    app = create_app(load_models_on_startup=False)
    app.dependency_overrides[get_auth_config] = lambda: TEST_CONFIG
    app.dependency_overrides[get_staff_answerer] = lambda: answerer
    with TestClient(app) as test_client:
        yield test_client


def ask(client: TestClient, question: Any = "Revenue by category?", user: TokenUser | None = STAFF):
    headers = auth_header(user) if user else {}
    return client.post("/staff/ask", json={"question": question}, headers=headers)


# --- Who may ask ----------------------------------------------------------------------


def test_without_a_token_is_401(client: TestClient, answerer: FakeAnswerer) -> None:
    assert ask(client, user=None).status_code == 401
    assert answerer.questions == []


def test_customer_token_is_403(client: TestClient, answerer: FakeAnswerer) -> None:
    assert ask(client, user=CUSTOMER).status_code == 403
    assert answerer.questions == []


# --- What may be asked ----------------------------------------------------------------


@pytest.mark.parametrize("question", ["", "   ", "x" * (MAX_MESSAGE_CHARS + 1)])
def test_empty_or_too_long_question_is_422(
    client: TestClient, answerer: FakeAnswerer, question: str
) -> None:
    assert ask(client, question=question).status_code == 422
    assert answerer.questions == []


def test_the_question_is_passed_on_trimmed(client: TestClient, answerer: FakeAnswerer) -> None:
    ask(client, question="  Revenue by category?  ")

    assert answerer.questions == ["Revenue by category?"]


# --- What comes back --------------------------------------------------------------------


def test_a_data_answer_has_sql_rows_and_chart(client: TestClient) -> None:
    response = ask(client)

    assert response.status_code == 200
    assert response.json() == {
        "route": "data_question",
        "answer": "Phones bring in the most revenue.",
        "data": {
            "status": "answered",
            "sql": REVENUE_BY_CATEGORY.sql,
            "columns": ["category", "revenue_jod"],
            # Money as exact strings: no fils lost to float rounding.
            "rows": [["phones", "12500.500"], ["laptops", "9800.000"]],
            "chart": {"kind": "bar", "x": "category", "y": "revenue_jod"},
            "attempts": 2,
            "errors": ['PostgreSQL returned an error: column "revenue" does not exist'],
        },
    }


def test_a_table_only_answer_has_no_axes(client: TestClient, answerer: FakeAnswerer) -> None:
    single_value = DataAnswer(
        status="answered",
        answer="33,641.500 JOD.",
        sql="SELECT 1",
        columns=("revenue_jod",),
        rows=((Decimal("33641.500"),),),
        chart=TABLE_ONLY,
        attempts=1,
        errors=(),
    )
    answerer.reply = StaffReply(
        route="data_question", answer=single_value.answer, data=single_value
    )

    data = ask(client).json()["data"]

    assert data["chart"] == {"kind": "table", "x": None, "y": None}
    assert data["rows"] == [["33641.500"]]


def test_a_fixed_reply_has_no_data(client: TestClient, answerer: FakeAnswerer) -> None:
    answerer.reply = StaffReply(route="other", answer=OTHER_REPLY_EN, data=None)

    response = ask(client, question="Delete order 1042.")

    assert response.status_code == 200
    assert response.json() == {"route": "other", "answer": OTHER_REPLY_EN, "data": None}


@pytest.mark.parametrize(
    "error",
    [
        ModelUnavailableError("429 rate limit"),
        RuntimeError("ANALYTICS_DATABASE_URL is not set"),
    ],
)
def test_failures_are_503_without_details(
    client: TestClient, answerer: FakeAnswerer, error: Exception
) -> None:
    answerer.error = error

    response = ask(client)

    assert response.status_code == 503
    assert response.json() == {"detail": UNAVAILABLE_MESSAGE}


# --- Values from Postgres as JSON -----------------------------------------------------


@pytest.mark.parametrize(
    ("value", "json_value"),
    [
        (Decimal("33641.500"), "33641.500"),
        (Decimal("1E+3"), "1000"),  # never scientific notation
        (datetime(2026, 10, 1, tzinfo=UTC), "2026-10-01T00:00:00+00:00"),
        (date(2026, 10, 1), "2026-10-01"),
        (timedelta(days=2), "2 days, 0:00:00"),
        (180, 180),
        (2.5, 2.5),
        (True, True),
        ("Amman", "Amman"),
        (None, None),
    ],
)
def test_json_cell(value: Any, json_value: Any) -> None:
    assert json_cell(value) == json_value
