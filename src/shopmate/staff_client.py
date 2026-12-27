"""What the Streamlit staff pages use to talk to the API (invoice upload, the saved
invoices, Ask your data).

Same idea as chat_client.py (which it reuses for errors): the UI only sends HTTP
requests to the backend and never imports the database or the LLM code. Kept out of
ui/ so it can be unit tested without running Streamlit.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx

from shopmate.chat_client import (
    CHAT_VALIDATION_MESSAGE,
    DEFAULT_API_URL,
    SESSION_EXPIRED_MESSAGE,
    BackendError,
    SessionExpiredError,
    error_detail,
    post_json,
    visitor_header,
)

# Longer than the backend's worst case for one invoice (3 LLM attempts x 30 s +
# backoff), so the page shows the backend's own error instead of giving up first.
UPLOAD_TIMEOUT_SECONDS = 120.0
UPLOAD_VALIDATION_MESSAGE = "Please choose a PDF file to upload."


@dataclass(frozen=True)
class InvoiceUploadResult:
    invoice_id: int
    status: str  # "ok" or "needs_review"
    reasons: list[dict[str, str]]  # [{"code": ..., "message": ...}], empty when ok
    already_uploaded: bool  # True: this exact file was saved before
    # The extracted values as JSON (amounts are strings like "1065.750"). Kept as a
    # plain dict: the UI only displays it, and must not import backend models.
    invoice: dict[str, Any]


def upload_invoice(
    pdf_bytes: bytes,
    file_name: str,
    token: str,
    api_url: str = DEFAULT_API_URL,
    client: httpx.Client | None = None,
    visitor_ip: str | None = None,
) -> InvoiceUploadResult:
    """POST the PDF to /staff/invoices as the logged-in staff member.

    Raises SessionExpiredError on 401 (log in again) and BackendError with the API's
    message for anything else that isn't 200/201. `client` is only passed by tests.
    """
    headers = {"Authorization": f"Bearer {token}", **visitor_header(visitor_ip)}
    files = {"file": (file_name, pdf_bytes, "application/pdf")}
    try:
        if client is None:
            with httpx.Client(base_url=api_url, timeout=UPLOAD_TIMEOUT_SECONDS) as own_client:
                response = own_client.post("/staff/invoices", files=files, headers=headers)
        else:
            response = client.post("/staff/invoices", files=files, headers=headers)
    except httpx.TimeoutException:
        raise BackendError("Reading the invoice took too long. Please try again.") from None
    except httpx.TransportError:
        raise BackendError(f"Can't reach the ShopMate API at {api_url}. Is it running?") from None

    if response.status_code == 401:
        raise SessionExpiredError(SESSION_EXPIRED_MESSAGE)
    if response.status_code not in (200, 201):
        raise BackendError(error_detail(response, UPLOAD_VALIDATION_MESSAGE))

    body = response.json()
    return InvoiceUploadResult(
        invoice_id=body["invoice_id"],
        status=body["status"],
        reasons=body["reasons"],
        already_uploaded=body["already_uploaded"],
        invoice=body["invoice"],
    )


# --- Saved invoices (GET /staff/invoices) ----------------------------------------------

# A database read, no LLM: if it takes longer than this, something is wrong.
LIST_TIMEOUT_SECONDS = 30.0
LIST_ERROR_MESSAGE = "The saved invoices can't be loaded right now. Please try again."
STATUS_LABELS = {"ok": "✅ OK", "needs_review": "⚠️ Needs review"}
MISSING_VALUE = "(missing)"


@dataclass(frozen=True)
class SavedInvoice:
    """One saved invoice from the database, as the API sent it."""

    invoice_id: int
    uploaded_at: datetime  # with its time zone
    file_name: str  # chosen by the uploader: show as plain text only
    status: str  # "ok" or "needs_review"
    reasons: list[dict[str, str]]  # [{"code": ..., "message": ...}], empty when ok
    invoice: dict[str, Any]  # same shape as InvoiceUploadResult.invoice


@dataclass(frozen=True)
class SavedInvoiceList:
    invoices: list[SavedInvoice]  # newest first
    limit: int  # the API lists at most this many; a full list means older ones exist


def list_saved_invoices(
    token: str,
    api_url: str = DEFAULT_API_URL,
    client: httpx.Client | None = None,
    visitor_ip: str | None = None,
) -> SavedInvoiceList:
    """GET /staff/invoices as the logged-in staff member: the newest saved invoices.

    Raises SessionExpiredError on 401 (log in again) and BackendError with the API's
    message for anything else that isn't 200 (403, 429, 503). `client` is only passed
    by tests.
    """
    headers = {"Authorization": f"Bearer {token}", **visitor_header(visitor_ip)}
    try:
        if client is None:
            with httpx.Client(base_url=api_url, timeout=LIST_TIMEOUT_SECONDS) as own_client:
                response = own_client.get("/staff/invoices", headers=headers)
        else:
            response = client.get("/staff/invoices", headers=headers)
    except httpx.TimeoutException:
        raise BackendError("Loading the saved invoices took too long. Please try again.") from None
    except httpx.TransportError:
        raise BackendError(f"Can't reach the ShopMate API at {api_url}. Is it running?") from None

    if response.status_code == 401:
        raise SessionExpiredError(SESSION_EXPIRED_MESSAGE)
    if response.status_code != 200:
        raise BackendError(error_detail(response, LIST_ERROR_MESSAGE))

    body = response.json()
    invoices = [
        SavedInvoice(
            invoice_id=item["invoice_id"],
            uploaded_at=datetime.fromisoformat(item["uploaded_at"]),
            file_name=item["file_name"],
            status=item["status"],
            reasons=item["reasons"],
            invoice=item["invoice"],
        )
        for item in body["invoices"]
    ]
    return SavedInvoiceList(invoices=invoices, limit=body["limit"])


def saved_invoice_rows(invoices: list[SavedInvoice]) -> list[dict[str, Any]]:
    """One row per saved invoice for the list's st.dataframe (newest first, as given).

    Times are shown in UTC and say so, rather than guessing the viewer's time zone.
    Amounts stay the API's exact strings ("1065.750").
    """
    return [
        {
            "Invoice": f"#{saved.invoice_id}",
            "Status": STATUS_LABELS.get(saved.status, saved.status),
            "Uploaded (UTC)": saved.uploaded_at.astimezone(UTC).strftime("%Y-%m-%d %H:%M"),
            "File": saved.file_name,
            "Supplier": shown_value(saved.invoice.get("supplier_name")),
            "Invoice no.": shown_value(saved.invoice.get("invoice_number")),
            "Total (JOD)": shown_value(saved.invoice.get("total")),
        }
        for saved in invoices
    ]


def shown_value(value: Any) -> str:
    """A field's value as text, or "(missing)" when the invoice didn't have it."""
    return MISSING_VALUE if value is None else str(value)


# --- Ask your data (POST /staff/ask) --------------------------------------------------


@dataclass(frozen=True)
class DataResult:
    """The data part of an answer: the SQL, the rows and the chart to draw."""

    status: str  # "answered", "cannot_answer" or "failed"
    sql: str | None
    columns: list[str]
    # As the API sent them: money as exact strings ("33641.500"), dates as ISO text.
    rows: list[list[Any]]
    chart_kind: str  # "bar", "line" or "table" (= no chart)
    chart_x: str | None  # the label column, None for "table"
    chart_y: str | None  # the number column, None for "table"
    attempts: int
    errors: list[str]  # why earlier SQL drafts failed


@dataclass(frozen=True)
class AskResult:
    route: str  # "data_question", "invoice_task" or "other"
    answer: str
    data: DataResult | None  # only for data_question


def ask_data(
    question: str,
    token: str,
    api_url: str = DEFAULT_API_URL,
    client: httpx.Client | None = None,
    visitor_ip: str | None = None,
) -> AskResult:
    """POST the question to /staff/ask as the logged-in staff member.

    Raises SessionExpiredError on 401 (log in again) and BackendError with the API's
    message for anything else that isn't 200. `client` is only passed by tests.
    """
    headers = {"Authorization": f"Bearer {token}", **visitor_header(visitor_ip)}
    response = post_json("/staff/ask", {"question": question}, api_url, client, headers)

    if response.status_code == 401:
        raise SessionExpiredError(SESSION_EXPIRED_MESSAGE)
    if response.status_code != 200:
        raise BackendError(error_detail(response, CHAT_VALIDATION_MESSAGE))

    body = response.json()
    data = None if body["data"] is None else data_result(body["data"])
    return AskResult(route=body["route"], answer=body["answer"], data=data)


def data_result(data: dict[str, Any]) -> DataResult:
    """The response's "data" object as a DataResult."""
    chart = data["chart"]
    return DataResult(
        status=data["status"],
        sql=data["sql"],
        columns=data["columns"],
        rows=data["rows"],
        chart_kind=chart["kind"],
        chart_x=chart["x"],
        chart_y=chart["y"],
        attempts=data["attempts"],
        errors=data["errors"],
    )


def chart_data(data: DataResult) -> dict[str, list[Any]]:
    """The two chart columns, ready for st.bar_chart / st.line_chart.

    Only for drawing, so exactness doesn't matter here: y values become floats, and for a
    line chart the x values become datetimes, so the axis is a real time axis instead of
    long ISO strings. The table keeps the exact values. Call only for "bar" or "line".
    """
    if data.chart_x is None or data.chart_y is None:
        raise ValueError(f"No chart to draw for chart kind {data.chart_kind!r}")
    x_index = data.columns.index(data.chart_x)
    y_index = data.columns.index(data.chart_y)

    x_values = [row[x_index] for row in data.rows]
    if data.chart_kind == "line":
        x_values = [datetime.fromisoformat(value) for value in x_values]
    y_values = [float(row[y_index]) for row in data.rows]
    return {data.chart_x: x_values, data.chart_y: y_values}


def table_rows(columns: list[str], rows: list[list[Any]]) -> list[dict[str, Any]]:
    """Rows as {column: value} dicts for st.dataframe, with exact values.

    Postgres allows two result columns with the same name (SELECT count(*), count(*)),
    but a dict can't hold both, so the repeats are renamed "count (2)", "count (3)".
    """
    names = unique_names(columns)
    return [dict(zip(names, row, strict=True)) for row in rows]


def unique_names(columns: list[str]) -> list[str]:
    """["count", "count"] -> ["count", "count (2)"]; other names stay as they are."""
    times_seen: dict[str, int] = {}
    names = []
    for column in columns:
        times_seen[column] = times_seen.get(column, 0) + 1
        count = times_seen[column]
        names.append(column if count == 1 else f"{column} ({count})")
    return names
