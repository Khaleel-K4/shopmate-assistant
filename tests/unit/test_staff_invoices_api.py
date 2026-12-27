"""API tests for POST /staff/invoices. No database, no LLM: the processor is a fake.
Real tokens, signed with a test key.
"""

from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from invoice_samples import make_invoice

from shopmate.api import staff
from shopmate.api.app import create_app
from shopmate.api.staff import UNAVAILABLE_MESSAGE, UNREADABLE_MESSAGE, get_invoice_processor
from shopmate.auth.dependencies import AuthConfig, get_auth_config
from shopmate.auth.tokens import TokenUser, create_access_token
from shopmate.invoices.extraction import ExtractionError, ExtractionUnavailableError
from shopmate.invoices.pdf_text import PdfTextError
from shopmate.invoices.processing import UploadOutcome
from shopmate.invoices.review import ReviewReason

TEST_CONFIG = AuthConfig(
    secret_key="unit-test-secret-key-at-least-32-chars",
    token_lifetime=timedelta(minutes=60),
)
STAFF = TokenUser(user_id=4, customer_id=None, role="staff")
CUSTOMER = TokenUser(user_id=1, customer_id=19, role="customer")
PDF = b"%PDF-1.4 fake invoice bytes"


def auth_header(user: TokenUser) -> dict[str, str]:
    token = create_access_token(user, TEST_CONFIG.secret_key, TEST_CONFIG.token_lifetime)
    return {"Authorization": f"Bearer {token}"}


class FakeProcessor:
    """Records each call and returns a canned outcome, or raises a canned error."""

    def __init__(self) -> None:
        self.calls: list[tuple[bytes, str, int]] = []
        self.error: Exception | None = None
        self.outcome = UploadOutcome(
            invoice_id=42,
            status="ok",
            reasons=(),
            invoice=make_invoice(),
            already_uploaded=False,
        )

    def __call__(self, pdf_bytes: bytes, file_name: str, uploaded_by: int) -> UploadOutcome:
        self.calls.append((pdf_bytes, file_name, uploaded_by))
        if self.error is not None:
            raise self.error
        return self.outcome


@pytest.fixture
def processor() -> FakeProcessor:
    return FakeProcessor()


@pytest.fixture
def client(processor: FakeProcessor) -> Iterator[TestClient]:
    app = create_app(load_models_on_startup=False)
    app.dependency_overrides[get_auth_config] = lambda: TEST_CONFIG
    app.dependency_overrides[get_invoice_processor] = lambda: processor
    with TestClient(app) as test_client:
        yield test_client


def upload(
    client: TestClient,
    content: bytes = PDF,
    file_name: str = "invoice_01.pdf",
    user: TokenUser | None = STAFF,
    content_type: str = "application/pdf",
):
    headers = auth_header(user) if user else {}
    return client.post(
        "/staff/invoices", files={"file": (file_name, content, content_type)}, headers=headers
    )


# --- Who may upload ---


def test_without_a_token_is_401(client: TestClient, processor: FakeProcessor) -> None:
    response = upload(client, user=None)

    assert response.status_code == 401
    assert processor.calls == []


def test_customer_token_is_403(client: TestClient, processor: FakeProcessor) -> None:
    response = upload(client, user=CUSTOMER)

    assert response.status_code == 403
    assert processor.calls == []


# --- Bad files never reach the processor (no LLM call) ---


@pytest.mark.parametrize("number", ["01", "09", "17"])
def test_demo_accepts_only_exact_sample_bytes_and_uses_safe_name(
    client: TestClient, processor: FakeProcessor, monkeypatch: pytest.MonkeyPatch, number: str
) -> None:
    monkeypatch.setenv("SHOPMATE_INVOICE_MODE", "samples")
    name = f"invoice_{number}.pdf"
    sample = (Path(__file__).resolve().parents[2] / "ui" / "samples" / name).read_bytes()
    assert upload(client, sample, "personal-name.pdf").status_code == 201
    assert upload(client, sample + b"changed", name).status_code == 400
    assert processor.calls == [(sample, name, STAFF.user_id)]


def test_demo_rejects_another_generated_invoice_but_local_accepts_it(
    client: TestClient, processor: FakeProcessor, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = Path(__file__).resolve().parents[2] / "data" / "invoices" / "invoice_02.pdf"
    data = path.read_bytes()
    monkeypatch.setenv("SHOPMATE_INVOICE_MODE", "samples")
    assert upload(client, data, "invoice_01.pdf").status_code == 400
    assert not processor.calls
    monkeypatch.delenv("SHOPMATE_INVOICE_MODE")
    assert upload(client, data, "local.pdf").status_code == 201
    assert processor.calls == [(data, "local.pdf", STAFF.user_id)]


def test_file_that_is_not_a_pdf_is_400(client: TestClient, processor: FakeProcessor) -> None:
    response = upload(client, content=b"MZ\x90\x00 an .exe renamed", file_name="invoice.pdf")

    assert response.status_code == 400
    assert response.json()["detail"] == "The file is not a PDF"
    assert processor.calls == []


def test_claimed_content_type_does_not_matter_only_the_bytes_do(
    client: TestClient, processor: FakeProcessor
) -> None:
    fake = upload(client, content=b"hello", content_type="application/pdf")
    real = upload(client, content=PDF, content_type="application/octet-stream")

    assert fake.status_code == 400
    assert real.status_code == 201


def test_empty_file_is_400(client: TestClient, processor: FakeProcessor) -> None:
    response = upload(client, content=b"")

    assert response.status_code == 400
    assert response.json()["detail"] == "The file is empty"
    assert processor.calls == []


def test_file_over_the_size_limit_is_413(
    client: TestClient, processor: FakeProcessor, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(staff, "MAX_UPLOAD_BYTES", 100)

    response = upload(client, content=PDF + b"x" * 100)

    assert response.status_code == 413
    assert processor.calls == []


def test_file_exactly_at_the_limit_is_accepted(
    client: TestClient, processor: FakeProcessor, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(staff, "MAX_UPLOAD_BYTES", len(PDF))

    assert upload(client).status_code == 201


def test_missing_file_field_is_422(client: TestClient) -> None:
    response = client.post("/staff/invoices", headers=auth_header(STAFF))

    assert response.status_code == 422


# --- A good upload ---


def test_staff_upload_returns_the_reviewed_invoice(
    client: TestClient, processor: FakeProcessor
) -> None:
    response = upload(client)

    assert response.status_code == 201
    body = response.json()
    assert body["invoice_id"] == 42
    assert body["status"] == "ok"
    assert body["reasons"] == []
    assert body["already_uploaded"] is False
    assert body["invoice"]["total"] == "1065.750"  # a string: exact fils, not a float
    assert body["invoice"]["line_items"][0]["description"] == 'Samsung 55" TV'


def test_processor_gets_the_bytes_the_name_and_the_token_user(
    client: TestClient, processor: FakeProcessor
) -> None:
    upload(client, file_name="supplier.pdf")

    assert processor.calls == [(PDF, "supplier.pdf", STAFF.user_id)]


def test_needs_review_reasons_are_returned(client: TestClient, processor: FakeProcessor) -> None:
    reason = ReviewReason("arithmetic", "Total: 1 + 2 tax = 3, but the invoice says 4")
    processor.outcome = UploadOutcome(42, "needs_review", (reason,), make_invoice(), False)

    body = upload(client).json()

    assert body["status"] == "needs_review"
    assert body["reasons"] == [{"code": "arithmetic", "message": reason.message}]


def test_already_uploaded_file_is_200_not_201(client: TestClient, processor: FakeProcessor) -> None:
    processor.outcome = UploadOutcome(42, "ok", (), make_invoice(), already_uploaded=True)

    response = upload(client)

    assert response.status_code == 200
    assert response.json()["already_uploaded"] is True


# --- File names ---


@pytest.mark.parametrize(
    ("sent", "stored"),
    [
        ("../../etc/passwd.pdf", "passwd.pdf"),
        ("C:\\Users\\clerk\\invoice 7.pdf", "invoice 7.pdf"),
        ("   ", "invoice.pdf"),
    ],
)
def test_file_names_are_reduced_to_a_safe_base_name(
    client: TestClient, processor: FakeProcessor, sent: str, stored: str
) -> None:
    upload(client, file_name=sent)

    assert processor.calls[0][1] == stored


def test_invisible_control_characters_are_removed_from_file_names() -> None:
    # Tested on the function directly: the HTTP client would already encode them.
    assert staff.clean_file_name("bad\x00name\x1b.pdf") == "badname.pdf"
    assert staff.clean_file_name(None) == "invoice.pdf"


def test_long_file_names_are_cut(client: TestClient, processor: FakeProcessor) -> None:
    upload(client, file_name="a" * 500 + ".pdf")

    assert len(processor.calls[0][1]) == staff.MAX_FILE_NAME_CHARS


# --- Errors from processing ---


def test_unusable_pdf_is_400_with_the_reason(client: TestClient, processor: FakeProcessor) -> None:
    processor.error = PdfTextError("This PDF has no text (is it a scan?)")

    response = upload(client)

    assert response.status_code == 400
    assert response.json()["detail"] == "This PDF has no text (is it a scan?)"


def test_unreadable_invoice_is_422_without_internal_details(
    client: TestClient, processor: FakeProcessor, caplog: pytest.LogCaptureFixture
) -> None:
    processor.error = ExtractionError("The extracted invoice is not valid: secret details")

    response = upload(client, file_name="confidential.pdf")

    assert response.status_code == 422
    assert response.json()["detail"] == UNREADABLE_MESSAGE
    assert "ExtractionError" in caplog.text
    assert "secret details" not in caplog.text
    assert "confidential.pdf" not in caplog.text


def test_unavailable_llm_is_503(client: TestClient, processor: FakeProcessor) -> None:
    processor.error = ExtractionUnavailableError("429 rate limit")

    response = upload(client)

    assert response.status_code == 503
    assert response.json()["detail"] == UNAVAILABLE_MESSAGE


def test_database_failure_is_503(client: TestClient, processor: FakeProcessor) -> None:
    processor.error = ConnectionError("database paused")

    response = upload(client)

    assert response.status_code == 503
    assert response.json()["detail"] == UNAVAILABLE_MESSAGE
