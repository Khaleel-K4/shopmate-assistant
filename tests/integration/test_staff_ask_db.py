"""Integration test: the real data wiring behind POST /staff/ask, on the real database (4.7).

answer_on_analytics_db opens a connection as the analytics role and runs the SQL flow
with the REAL guard and executor. Only the two models are fakes (no LLM, no quota). So
this checks what the unit tests replace with fakes: login as the read-only role ->
guard -> read-only run -> rows and chart in the answer.

Opt-in only: uv run pytest -m integration (needs ANALYTICS_DATABASE_URL in .env).
"""

from typing import Any

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from shopmate.agents.sql_flow import SqlDraft
from shopmate.analytics.schema_description import ORDER_STATUSES
from shopmate.api.staff_ask import answer_on_analytics_db
from shopmate.config import get_settings

pytestmark = pytest.mark.integration

ORDERS_BY_STATUS = (
    "SELECT status, count(*) AS orders FROM orders GROUP BY status ORDER BY orders DESC"
)


class FixedSqlWriter:
    """Stands in for the SQL model: always drafts the same query."""

    def __init__(self, sql: str) -> None:
        self.sql = sql

    def with_structured_output(self, schema: Any, **kwargs: Any) -> "FixedSqlWriter":
        return self

    def invoke(self, messages: Any, *args: Any, **kwargs: Any) -> SqlDraft:
        return SqlDraft(sql=self.sql, cannot_answer_reason=None)


def test_a_data_question_runs_on_the_analytics_database() -> None:
    if get_settings().analytics_database_url is None:
        pytest.skip("ANALYTICS_DATABASE_URL is not set in .env")
    summary_model = GenericFakeChatModel(messages=iter([AIMessage("Most orders are delivered.")]))

    data = answer_on_analytics_db(
        "How many orders are in each status?",
        FixedSqlWriter(ORDERS_BY_STATUS),  # type: ignore[arg-type]
        summary_model,
    )

    assert data.status == "answered"
    assert data.answer == "Most orders are delivered."
    assert data.sql is not None and "analytics.orders" in data.sql  # the guard's rewrite ran
    assert data.columns == ("status", "orders")
    assert {status for status, _ in data.rows} <= set(ORDER_STATUSES)
    assert sum(count for _, count in data.rows) > 0
    assert data.chart.kind == "bar"
