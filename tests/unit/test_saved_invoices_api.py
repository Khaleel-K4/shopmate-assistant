"""API tests for GET /staff/invoices (the "Saved invoices" list, step 6.6).

No database: the lister is a fake that returns canned entries or raises. Real tokens,
signed with a test key.
"""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from invoice_samples import make_invoice

from shopmate.api.app import create_app
from shopmate.api.staff import LIST_UNAVAILABLE_MESSAGE, get_invoice_lister
from shopmate.auth.dependencies import AuthConfig, get_auth_config
from shopmate.auth.tokens import TokenUser, create_access_token
from shopmate.db.invoices import MAX_LISTED_INVOICES, InvoiceListEntry
from shopmate.invoices.review import ReviewReason
from shopmate.rate_limiter import RateLimits

TEST_CONFIG = AuthConfig(
    secret_key="unit-test-secret-key-at-least-32-chars",
    token_lifetime=timedelta(minutes=60),
)
STAFF = TokenUser(user_id=4, customer_id=None, role="staff")
CUSTOMER = TokenUser(user_id=1, customer_id=19, role="customer")

NEWER = InvoiceListEntry(
    invoice_id=16,
    uploaded_at=datetime(2026, 11, 20, 9, 30, tzinfo=UTC),
    file_name="invoice_09.pdf",
    status="needs_review",
    reasons=(ReviewReason("arithmetic", "Total: 918.750 + 147.000 tax = 1065.750, not 1165.750"),),
    invoice=make_invoice(total="1165.750"),
)
OLDER = InvoiceListEntry(
    invoice_id=15,
    uploaded_at=datetime(2026, 11, 10, 14, 5, tzinfo=UTC),
    file_name="invoice_01.pdf",
    status="ok",
    reasons=(),
    invoice=make_invoice(),
)


def auth_header(user: TokenUser) -> dict[str, str]:
    token = create_access_token(user, TEST_CONFIG.secret_key, TEST_CONFIG.token_lifetime)
    return {"Authorization": f"Bearer {token}"}


class FakeLister:
    """Counts calls and returns canned entries, or raises a canned error."""

    def __init__(self) -> None:
        self.calls = 0
        self.entries = [NEWER, OLDER]
        self.error: Exception | None = None

    def __call__(self) -> list[InvoiceListEntry]:
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.entries


@pytest.fixture
def lister() -> FakeLister:
    return FakeLister()


def build_client(lister: FakeLister, rate_limits: RateLimits | None = None) -> TestClient:
    app = create_app(load_models_on_startup=False, rate_limits=rate_limits)
    app.dependency_overrides[get_auth_config] = lambda: TEST_CONFIG
    app.dependency_overrides[get_invoice_lister] = lambda: lister
    return TestClient(app)


@pytest.fixture
def client(lister: FakeLister) -> Iterator[TestClient]:
    with build_client(lister) as test_client:
        yield test_client


def list_invoices(client: TestClient, user: TokenUser | None = STAFF):
    headers = auth_header(user) if user else {}
    return client.get("/staff/invoices", headers=headers)


# --- Who may list ---


def test_without_a_token_is_401(client: TestClient, lister: FakeLister) -> None:
    response = list_invoices(client, user=None)

    assert response.status_code == 401
    assert lister.calls == 0


def test_customer_token_is_403(client: TestClient, lister: FakeLister) -> None:
    response = list_invoices(client, user=CUSTOMER)

    assert response.status_code == 403
    assert lister.calls == 0


# --- What staff get ---


def test_staff_get_the_saved_invoices_in_the_listers_order(client: TestClient) -> None:
    response = list_invoices(client)

    assert response.status_code == 200
    body = response.json()
    assert [invoice["invoice_id"] for invoice in body["invoices"]] == [16, 15]  # newest first
    assert body["limit"] == MAX_LISTED_INVOICES


def test_an_entry_has_its_file_status_reasons_and_line_items(client: TestClient) -> None:
    newer = list_invoices(client).json()["invoices"][0]

    assert newer["file_name"] == "invoice_09.pdf"
    assert newer["status"] == "needs_review"
    assert newer["reasons"] == [{"code": "arithmetic", "message": NEWER.reasons[0].message}]
    assert [item["description"] for item in newer["invoice"]["line_items"]] == [
        'Samsung 55" TV',
        "HDMI cable 2m",
    ]


def test_amounts_are_exact_strings_and_the_time_keeps_its_zone(client: TestClient) -> None:
    newer = list_invoices(client).json()["invoices"][0]

    assert newer["invoice"]["total"] == "1165.750"  # a string: exact fils, not a float
    assert newer["invoice"]["line_items"][1]["unit_price"] == "3.750"
    assert datetime.fromisoformat(newer["uploaded_at"]) == NEWER.uploaded_at


def test_an_ok_invoice_has_no_reasons(client: TestClient) -> None:
    older = list_invoices(client).json()["invoices"][1]

    assert older["status"] == "ok"
    assert older["reasons"] == []


def test_no_saved_invoices_is_an_empty_list(client: TestClient, lister: FakeLister) -> None:
    lister.entries = []

    response = list_invoices(client)

    assert response.status_code == 200
    assert response.json() == {"invoices": [], "limit": MAX_LISTED_INVOICES}


# --- Failures and limits ---


def test_database_failure_is_503_without_details(
    client: TestClient, lister: FakeLister, caplog: pytest.LogCaptureFixture
) -> None:
    lister.error = ConnectionError("connection to db.example.supabase.co failed: password=...")

    response = list_invoices(client)

    assert response.status_code == 503
    assert response.json()["detail"] == LIST_UNAVAILABLE_MESSAGE
    assert "ConnectionError" in caplog.text
    assert "db.example.supabase.co" not in caplog.text
    assert "password=" not in caplog.text


def test_light_rate_limit_gives_429_before_the_database_is_asked(lister: FakeLister) -> None:
    limits = RateLimits(
        ai_per_visitor_per_minute=100,
        ai_per_visitor_per_day=100,
        ai_per_account_per_day=100,
        model_calls_per_day=100,
        light_per_visitor_per_minute=2,
    )
    with build_client(lister, limits) as client:
        statuses = [list_invoices(client).status_code for _ in range(3)]
        refused = list_invoices(client)

    assert statuses == [200, 200, 429]
    assert "Retry-After" in refused.headers
    assert lister.calls == 2  # the refused requests never reached the database


def test_upload_and_list_share_the_path_but_not_the_method(client: TestClient) -> None:
    # POST is the upload (tested in test_staff_invoices_api.py); other methods are refused.
    response = client.delete("/staff/invoices", headers=auth_header(STAFF))

    assert response.status_code == 405
