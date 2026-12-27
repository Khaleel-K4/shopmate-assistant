"""Request and response bodies of the API.

Pydantic validates every request before our code runs: an empty or oversized message
is rejected with 422 automatically, and the response shape is documented in Swagger.
"""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints

from shopmate.agents.sql_flow import Status
from shopmate.agents.staff_router import Route
from shopmate.analytics.chart_spec import ChartKind
from shopmate.db.orders import MAX_ORDER_ID
from shopmate.invoices.schemas import Invoice

# 1000 characters is plenty for a support question, and caps what one request can
# make us send to the LLM (cost, latency, and room for prompt-injection payloads).
MAX_MESSAGE_CHARS = 1000

Message = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_MESSAGE_CHARS)
]


class ChatRequest(BaseModel):
    message: Message
    # Which of this user's conversations to continue (the UI makes a new one at login).
    # Pydantic accepts only a real UUID, so nothing odd ends up in the memory key.
    conversation_id: UUID


class ChatResponse(BaseModel):
    answer: str
    citations: list[str]  # policy files the answer is based on, e.g. ["returns.md"]
    answered: bool  # False = not sure or gave up; the UI then offers a support ticket
    tool_activity: list[str]  # what the assistant looked up, e.g. ["Checked order #1099"]


class HealthResponse(BaseModel):
    status: str


# 254 is the longest email address SMTP allows. Plain `str` instead of pydantic's
# EmailStr: that needs an extra dependency, and a malformed email simply won't match
# any account anyway.
Email = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=254)]
# The cap is a guard, not a password rule: hashing is deliberately slow, so we refuse
# to spend it on a 1 MB "password". Passwords are never stripped: spaces count.
Password = Annotated[str, StringConstraints(min_length=1, max_length=128)]


class LoginRequest(BaseModel):
    email: Email
    password: Password = Field(repr=False)


class LoginResponse(BaseModel):
    access_token: str = Field(repr=False)
    token_type: Literal["bearer"] = "bearer"  # the OAuth2 convention clients expect
    expires_in: int  # seconds until the token stops working
    role: Literal["customer", "staff"]


class TicketRequest(BaseModel):
    # The customer's question that the assistant couldn't answer, sent by the UI's
    # "Open a support ticket" button. Same limits as a chat message.
    message: Message
    order_id: int | None = Field(default=None, ge=1, le=MAX_ORDER_ID)


class TicketResponse(BaseModel):
    ticket_id: int


class MeResponse(BaseModel):
    user_id: int
    customer_id: int | None
    role: Literal["customer", "staff"]


class ReviewReasonResponse(BaseModel):
    code: str  # missing_field, unknown_supplier, duplicate_number or arithmetic
    message: str


class InvoiceUploadResponse(BaseModel):
    invoice_id: int
    status: Literal["ok", "needs_review"]
    reasons: list[ReviewReasonResponse]  # empty when status is "ok"
    # True: this exact file was uploaded before; the saved invoice is returned unchanged.
    already_uploaded: bool
    # The extracted values. Amounts are JSON strings ("1065.750") so no fils are lost.
    invoice: Invoice


class SavedInvoiceResponse(BaseModel):
    """One saved invoice in the staff list (GET /staff/invoices)."""

    invoice_id: int
    uploaded_at: datetime  # when it was saved, with its time zone (ISO 8601 in JSON)
    # The uploaded file's base name (api/staff.py clean_file_name). Chosen by whoever
    # uploaded it, so the UI shows it as plain text only.
    file_name: str
    status: Literal["ok", "needs_review"]
    reasons: list[ReviewReasonResponse]  # empty when status is "ok"
    invoice: Invoice  # the values as stored; amounts are exact strings, as above


class SavedInvoiceListResponse(BaseModel):
    invoices: list[SavedInvoiceResponse]  # newest first
    # At most this many are listed. A full list means older invoices exist too.
    limit: int


class AskRequest(BaseModel):
    # Same limits as a chat message: the question goes to the router and SQL models.
    question: Message


# One table cell as JSON. Money (Decimal in Python) arrives as an exact string such as
# "33641.500", dates and timestamps as ISO text (see api/staff_ask.py json_cell).
Cell = str | int | float | bool | None


class ChartResponse(BaseModel):
    kind: ChartKind  # "bar", "line" or "table" (table = no chart)
    x: str | None  # the label column (names or dates); None for "table"
    y: str | None  # the number column; None for "table"


class DataResponse(BaseModel):
    status: Status  # "answered", "cannot_answer" or "failed"
    sql: str | None  # the SQL that ran (the guard's rewrite), else the last draft
    columns: list[str]
    rows: list[list[Cell]]
    chart: ChartResponse
    attempts: int  # SQL drafts written for this question (at most 3)
    errors: list[str]  # why earlier drafts failed, shown to staff for transparency


class AskResponse(BaseModel):
    route: Route  # "data_question", "invoice_task" or "other"
    answer: str
    data: DataResponse | None  # only for data_question
