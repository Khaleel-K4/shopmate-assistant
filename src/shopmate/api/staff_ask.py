"""POST /staff/ask: staff ask about the store in plain language ("Ask your data", 4.7).

The staff router (agents/staff_router.py) decides what the message is:
* data_question -> the SQL flow (agents/sql_flow.py), on a connection as the read-only
  analytics role that is opened only for this route;
* invoice_task / other -> a fixed reply.

Who is asking comes from the token (staff only: 401 / 403 via require_staff). The
question itself is never trusted: the router is not a security boundary, and any SQL
it leads to passes the SQL guard and runs in a read-only transaction (docs/security.md).
"""

import logging
from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status
from langchain_core.language_models import BaseChatModel

from shopmate.agents.sql_flow import DataAnswer, answer_data_question
from shopmate.agents.staff_router import StaffReply, answer_staff_message
from shopmate.analytics.executor import QueryResult, run_read_only
from shopmate.analytics.sql_guard import SafeQuery
from shopmate.api.limits import RequestLimits, get_request_limits
from shopmate.api.schemas import AskRequest, AskResponse, Cell, ChartResponse, DataResponse
from shopmate.auth.dependencies import require_staff
from shopmate.auth.tokens import TokenUser
from shopmate.db.analytics_role import get_analytics_connection
from shopmate.llm import get_chat_model
from shopmate.observability import trace_request

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/staff", tags=["staff"])

UNAVAILABLE_MESSAGE = "Ask your data is temporarily unavailable. Please try again in a minute."

# question -> the router's reply (with the data answer for data questions)
StaffAnswerer = Callable[[str], StaffReply]


def answer_with_router(question: str) -> StaffReply:
    """The real answerer: the lite model routes; data questions run on the analytics DB."""
    sql_model = get_chat_model("main")
    lite_model = get_chat_model("lite")

    def answer_data(data_question: str) -> DataAnswer:
        return answer_on_analytics_db(data_question, sql_model, lite_model)

    return answer_staff_message(question, lite_model, answer_data)


def answer_on_analytics_db(
    question: str, sql_model: BaseChatModel, summary_model: BaseChatModel
) -> DataAnswer:
    """Run the SQL flow, with its queries on a short-lived analytics connection.

    The connection logs in as the read-only role (never the admin user), is opened only
    when the router chose data_question, and is closed when the answer is ready. Each
    query still gets its own read-only, time-limited transaction (analytics/executor.py).
    """
    with get_analytics_connection() as conn:

        def run_query(query: SafeQuery) -> QueryResult:
            return run_read_only(conn, query)

        return answer_data_question(question, sql_model, summary_model, run_query)


def get_staff_answerer() -> StaffAnswerer:
    """FastAPI dependency: what answers staff questions. Tests replace it with a fake."""
    return answer_with_router


@router.post(
    "/ask",
    responses={
        401: {"description": "Not logged in"},
        403: {"description": "Not a staff account"},
        422: {"description": "The question is empty or longer than 1000 characters"},
        429: {"description": "Over a rate limit or today's AI budget (see Retry-After)"},
        503: {"description": "The AI service or the analytics database is unavailable"},
    },
)
def ask_question(
    request: AskRequest,
    user: Annotated[TokenUser, Depends(require_staff)],
    answer: Annotated[StaffAnswerer, Depends(get_staff_answerer)],
    limits: Annotated[RequestLimits, Depends(get_request_limits)],
) -> AskResponse:
    """Answer a staff question: route it, and for data questions run read-only SQL.

    A plain `def` (not `async def`): the models and the database block, and FastAPI runs
    plain functions in a thread pool so other requests aren't stuck.
    """
    with limits.ai_request(user.user_id):
        try:
            # One Langfuse trace per question (a no-op without Langfuse keys).
            with trace_request("staff ask", user.user_id, request_input=request.question) as trace:
                reply = answer(request.question)
                trace.set_output(reply.answer)
        except Exception as error:
            logger.error("Answering a staff question failed (%s)", type(error).__name__)
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, UNAVAILABLE_MESSAGE) from None

    return ask_response(reply)


def ask_response(reply: StaffReply) -> AskResponse:
    """The router's reply as the API's response body."""
    data = None if reply.data is None else data_response(reply.data)
    return AskResponse(route=reply.route, answer=reply.answer, data=data)


def data_response(data: DataAnswer) -> DataResponse:
    """The SQL flow's result as JSON-ready fields."""
    return DataResponse(
        status=data.status,
        sql=data.sql,
        columns=list(data.columns),
        rows=[[json_cell(value) for value in row] for row in data.rows],
        chart=ChartResponse(kind=data.chart.kind, x=data.chart.x, y=data.chart.y),
        attempts=data.attempts,
        errors=list(data.errors),
    )


def json_cell(value: Any) -> Cell:
    """One value from Postgres, ready for JSON.

    Decimal becomes an exact string ("33641.500", never 33641.5): the same rule as
    invoice amounts, because a float could lose fils. Dates and timestamps become ISO
    8601 text. Numbers, text, booleans and NULL stay as they are. Anything else (an
    interval, for example) becomes its text form.
    """
    if value is None or isinstance(value, bool | int | float | str):
        return value
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime | date):
        return value.isoformat()
    return str(value)
