"""Unit tests for the staff UI's API client, with a fake HTTP transport (no server)."""

import json
from datetime import UTC, datetime

import httpx
import pytest

from shopmate.chat_client import CHAT_VALIDATION_MESSAGE, BackendError, SessionExpiredError
from shopmate.staff_client import (
    UPLOAD_VALIDATION_MESSAGE,
    DataResult,
    ask_data,
    chart_data,
    list_saved_invoices,
    saved_invoice_rows,
    table_rows,
    upload_invoice,
)

TOKEN = "header.payload.signature"
PDF = b"%PDF-1.4 test"
INVOICE_JSON = {
    "supplier_name": "Al-Noor Electronics Trading Co.",
    "invoice_number": "INV-2026-0118",
    "invoice_date": "2026-01-20",
    "currency": "JOD",
    "line_items": [],
    "subtotal": "1764.200",
    "tax": "282.272",
    "total": "2046.472",
}


def client_returning(status_code: int, body: dict | None = None) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, json=body)

    return httpx.Client(base_url="http://api.test", transport=httpx.MockTransport(handler))


def upload_body(**changes: object) -> dict:
    body = {
        "invoice_id": 15,
        "status": "ok",
        "reasons": [],
        "already_uploaded": False,
        "invoice": INVOICE_JSON,
    }
    body.update(changes)
    return body


def test_successful_upload_is_parsed() -> None:
    result = upload_invoice(PDF, "a.pdf", TOKEN, client=client_returning(201, upload_body()))

    assert result.invoice_id == 15
    assert result.status == "ok"
    assert result.reasons == []
    assert result.already_uploaded is False
    assert result.invoice["total"] == "2046.472"


def test_already_uploaded_file_is_a_success_too() -> None:
    client = client_returning(200, upload_body(already_uploaded=True))

    assert upload_invoice(PDF, "a.pdf", TOKEN, client=client).already_uploaded is True


def test_needs_review_reasons_are_kept() -> None:
    reasons = [{"code": "arithmetic", "message": "Total: ..."}]
    client = client_returning(201, upload_body(status="needs_review", reasons=reasons))

    result = upload_invoice(PDF, "a.pdf", TOKEN, client=client)

    assert result.status == "needs_review"
    assert result.reasons == reasons


def test_request_is_a_multipart_upload_with_the_token() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(201, json=upload_body())

    client = httpx.Client(base_url="http://api.test", transport=httpx.MockTransport(handler))
    upload_invoice(PDF, "supplier.pdf", TOKEN, client=client)

    request = seen[0]
    assert request.url.path == "/staff/invoices"
    assert request.headers["Authorization"] == f"Bearer {TOKEN}"
    assert request.headers["Content-Type"].startswith("multipart/form-data")
    assert b'filename="supplier.pdf"' in request.content
    assert PDF in request.content


def test_401_means_log_in_again() -> None:
    with pytest.raises(SessionExpiredError):
        upload_invoice(PDF, "a.pdf", TOKEN, client=client_returning(401, {"detail": "x"}))


@pytest.mark.parametrize(
    ("status_code", "detail"),
    [
        (400, "The file is not a PDF"),
        (403, "Staff only"),
        (413, "The file is larger than 5 MB"),
        (422, "The invoice could not be read automatically."),  # our own 422: a string
        (503, "Invoice processing is temporarily unavailable."),
    ],
)
def test_api_errors_show_the_apis_message(status_code: int, detail: str) -> None:
    client = client_returning(status_code, {"detail": detail})

    with pytest.raises(BackendError, match=detail):
        upload_invoice(PDF, "a.pdf", TOKEN, client=client)


def test_fastapis_own_422_list_becomes_a_friendly_message() -> None:
    client = client_returning(422, {"detail": [{"msg": "Field required"}]})

    with pytest.raises(BackendError, match=UPLOAD_VALIDATION_MESSAGE):
        upload_invoice(PDF, "a.pdf", TOKEN, client=client)


def test_unreachable_api_is_a_friendly_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    client = httpx.Client(base_url="http://api.test", transport=httpx.MockTransport(handler))

    with pytest.raises(BackendError, match="Can't reach the ShopMate API"):
        upload_invoice(PDF, "a.pdf", TOKEN, client=client)


def test_timeout_is_a_friendly_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    client = httpx.Client(base_url="http://api.test", transport=httpx.MockTransport(handler))

    with pytest.raises(BackendError, match="took too long"):
        upload_invoice(PDF, "a.pdf", TOKEN, client=client)


# --- Saved invoices (step 6.6) ------------------------------------------------------------


def saved_body(**changes: object) -> dict:
    """A GET /staff/invoices answer with one needs_review invoice."""
    item = {
        "invoice_id": 16,
        "uploaded_at": "2026-11-20T09:30:00Z",
        "file_name": "invoice_09.pdf",
        "status": "needs_review",
        "reasons": [{"code": "arithmetic", "message": "Total: ..."}],
        "invoice": INVOICE_JSON,
    }
    item.update(changes)
    return {"invoices": [item], "limit": 50}


def test_saved_invoices_are_parsed() -> None:
    result = list_saved_invoices(TOKEN, client=client_returning(200, saved_body()))

    assert result.limit == 50
    [saved] = result.invoices
    assert saved.invoice_id == 16
    assert saved.uploaded_at == datetime(2026, 11, 20, 9, 30, tzinfo=UTC)
    assert saved.file_name == "invoice_09.pdf"
    assert saved.status == "needs_review"
    assert saved.reasons == [{"code": "arithmetic", "message": "Total: ..."}]
    assert saved.invoice["total"] == "2046.472"


def test_saved_invoices_are_a_get_with_the_token() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"invoices": [], "limit": 50})

    client = httpx.Client(base_url="http://api.test", transport=httpx.MockTransport(handler))
    result = list_saved_invoices(TOKEN, client=client, visitor_ip="203.0.113.7")

    assert result.invoices == []
    [request] = seen
    assert request.method == "GET"
    assert request.url.path == "/staff/invoices"
    assert request.headers["Authorization"] == f"Bearer {TOKEN}"
    assert request.headers["X-Visitor-IP"] == "203.0.113.7"


def test_saved_invoices_401_means_log_in_again() -> None:
    with pytest.raises(SessionExpiredError):
        list_saved_invoices(TOKEN, client=client_returning(401, {"detail": "expired"}))


@pytest.mark.parametrize(
    ("status_code", "detail"),
    [
        (403, "Staff only"),
        (429, "Too many requests. Please wait 25 seconds and try again."),
        (503, "The saved invoices can't be loaded right now. Please try again."),
    ],
)
def test_saved_invoices_errors_show_the_apis_message(status_code: int, detail: str) -> None:
    client = client_returning(status_code, {"detail": detail})

    with pytest.raises(BackendError) as error:
        list_saved_invoices(TOKEN, client=client)

    assert str(error.value) == detail
    assert not isinstance(error.value, SessionExpiredError)


def test_saved_invoices_unreachable_api_is_a_friendly_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    client = httpx.Client(base_url="http://api.test", transport=httpx.MockTransport(handler))

    with pytest.raises(BackendError, match="Can't reach the ShopMate API"):
        list_saved_invoices(TOKEN, "http://api.test", client=client)


def test_saved_invoice_rows_are_plain_text_in_utc() -> None:
    body = saved_body(uploaded_at="2026-11-20T12:30:00+03:00")  # 09:30 UTC, sent in Amman time
    saved = list_saved_invoices(TOKEN, client=client_returning(200, body)).invoices

    assert saved_invoice_rows(saved) == [
        {
            "Invoice": "#16",
            "Status": "⚠️ Needs review",
            "Uploaded (UTC)": "2026-11-20 09:30",
            "File": "invoice_09.pdf",
            "Supplier": "Al-Noor Electronics Trading Co.",
            "Invoice no.": "INV-2026-0118",
            "Total (JOD)": "2046.472",  # the exact string, not a float
        }
    ]


def test_saved_invoice_rows_show_missing_fields() -> None:
    invoice = {**INVOICE_JSON, "supplier_name": None, "total": None}
    body = saved_body(status="ok", reasons=[], invoice=invoice)
    saved = list_saved_invoices(TOKEN, client=client_returning(200, body)).invoices

    [row] = saved_invoice_rows(saved)

    assert row["Status"] == "✅ OK"
    assert row["Supplier"] == "(missing)"
    assert row["Total (JOD)"] == "(missing)"


# --- Ask your data ----------------------------------------------------------------------

DATA_JSON = {
    "status": "answered",
    "sql": "SELECT category, revenue_jod FROM analytics.order_items LIMIT 200",
    "columns": ["category", "revenue_jod"],
    "rows": [["phones", "12500.500"], ["laptops", "9800.000"]],
    "chart": {"kind": "bar", "x": "category", "y": "revenue_jod"},
    "attempts": 1,
    "errors": [],
}


def data_result(**changes: object) -> DataResult:
    fields = {
        "status": "answered",
        "sql": "SELECT 1",
        "columns": ["category", "revenue_jod"],
        "rows": [["phones", "12500.500"], ["laptops", "9800.000"]],
        "chart_kind": "bar",
        "chart_x": "category",
        "chart_y": "revenue_jod",
        "attempts": 1,
        "errors": [],
    }
    fields.update(changes)
    return DataResult(**fields)  # type: ignore[arg-type]


def test_a_data_answer_is_parsed() -> None:
    body = {"route": "data_question", "answer": "Phones lead.", "data": DATA_JSON}

    result = ask_data("Revenue by category?", TOKEN, client=client_returning(200, body))

    assert result.route == "data_question"
    assert result.answer == "Phones lead."
    assert result.data == data_result(sql=DATA_JSON["sql"])


def test_a_fixed_reply_has_no_data() -> None:
    body = {"route": "other", "answer": "I can help with two things...", "data": None}

    result = ask_data("Delete order 1042.", TOKEN, client=client_returning(200, body))

    assert result.data is None


def test_the_question_is_sent_as_json_with_the_token() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/staff/ask"
        assert request.headers["Authorization"] == f"Bearer {TOKEN}"
        assert json.loads(request.content) == {"question": "Revenue?"}
        return httpx.Response(200, json={"route": "other", "answer": "x", "data": None})

    client = httpx.Client(base_url="http://api.test", transport=httpx.MockTransport(handler))

    ask_data("Revenue?", TOKEN, client=client)


def test_ask_401_means_log_in_again() -> None:
    with pytest.raises(SessionExpiredError):
        ask_data("Revenue?", TOKEN, client=client_returning(401, {"detail": "x"}))


def test_ask_503_shows_the_apis_message() -> None:
    client = client_returning(503, {"detail": "Ask your data is temporarily unavailable."})

    with pytest.raises(BackendError, match="temporarily unavailable"):
        ask_data("Revenue?", TOKEN, client=client)


def test_ask_validation_error_becomes_a_friendly_message() -> None:
    client = client_returning(422, {"detail": [{"msg": "String should have at most 1000 chars"}]})

    with pytest.raises(BackendError) as error:
        ask_data("Revenue?", TOKEN, client=client)
    assert str(error.value) == CHAT_VALIDATION_MESSAGE


def test_bar_chart_data_has_float_heights_and_text_labels() -> None:
    assert chart_data(data_result()) == {
        "category": ["phones", "laptops"],
        "revenue_jod": [12500.5, 9800.0],
    }


def test_line_chart_data_has_real_datetimes() -> None:
    result = data_result(
        columns=["month", "orders"],
        rows=[["2026-09-01T00:00:00+00:00", 38], ["2026-10-01T00:00:00+00:00", 45]],
        chart_kind="line",
        chart_x="month",
        chart_y="orders",
    )

    assert chart_data(result) == {
        "month": [datetime(2026, 9, 1, tzinfo=UTC), datetime(2026, 10, 1, tzinfo=UTC)],
        "orders": [38.0, 45.0],
    }


def test_chart_data_works_when_the_label_is_the_second_column() -> None:
    result = data_result(columns=["revenue_jod", "category"], rows=[["12500.500", "phones"]])

    assert chart_data(result) == {"category": ["phones"], "revenue_jod": [12500.5]}


def test_there_is_no_chart_data_for_table_only() -> None:
    with pytest.raises(ValueError, match="table"):
        chart_data(data_result(chart_kind="table", chart_x=None, chart_y=None))


def test_table_rows_keep_exact_values() -> None:
    rows = table_rows(["category", "revenue_jod"], [["phones", "12500.500"]])

    assert rows == [{"category": "phones", "revenue_jod": "12500.500"}]


def test_table_rows_rename_repeated_column_names() -> None:
    rows = table_rows(["count", "count", "city", "count"], [[1, 2, "Amman", 3]])

    assert rows == [{"count": 1, "count (2)": 2, "city": "Amman", "count (3)": 3}]


# --- the visitor's address, for the API's rate limits (step 6.3) --------------------------


def test_staff_calls_tell_the_api_who_the_visitor_is() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/staff/invoices":
            return httpx.Response(201, json=upload_body())
        return httpx.Response(200, json={"route": "other", "answer": "No.", "data": None})

    client = httpx.Client(base_url="http://api.test", transport=httpx.MockTransport(handler))
    upload_invoice(PDF, "invoice.pdf", TOKEN, client=client, visitor_ip="203.0.113.7")
    ask_data("Revenue?", TOKEN, client=client, visitor_ip="203.0.113.7")

    assert [request.headers["X-Visitor-IP"] for request in seen] == ["203.0.113.7"] * 2


def test_a_429_shows_the_apis_message_to_staff() -> None:
    detail = "The demo's AI budget for today is used up. It resets at 00:00 UTC."

    with pytest.raises(BackendError, match="AI budget for today is used up"):
        ask_data("Revenue?", TOKEN, client=client_returning(429, {"detail": detail}))
    with pytest.raises(BackendError, match="AI budget for today is used up"):
        upload_invoice(PDF, "invoice.pdf", TOKEN, client=client_returning(429, {"detail": detail}))
