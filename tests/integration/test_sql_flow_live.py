"""Live test: one real question through the whole Ask-your-data flow (Phase 4.4).

Real models (2+ calls of free-tier quota) and the real database, as the analytics role.
Opt-in only: uv run pytest -m llm (also needs ANALYTICS_DATABASE_URL in .env).
"""

import psycopg
import pytest

from shopmate.agents.sql_flow import answer_data_question
from shopmate.analytics.executor import QueryResult, run_read_only
from shopmate.analytics.sql_guard import SafeQuery
from shopmate.llm import get_chat_model

pytestmark = pytest.mark.llm


def test_a_real_question_gets_the_right_number(analytics_read_conn: psycopg.Connection) -> None:
    row = analytics_read_conn.execute(
        "SELECT count(*) FROM analytics.orders WHERE status = 'delivered'"
    ).fetchone()
    assert row is not None
    expected = row[0]

    def run_query(query: SafeQuery) -> QueryResult:
        return run_read_only(analytics_read_conn, query)

    result = answer_data_question(
        "How many orders have been delivered?",
        get_chat_model("main"),
        get_chat_model("lite"),
        run_query,
    )

    assert result.status == "answered", result.errors
    assert expected in result.rows[0]
    assert str(expected) in result.answer
