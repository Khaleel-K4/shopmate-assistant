"""Unit tests for the staff router (agents/staff_router.py).

Everything is fake: the routing model returns scripted decisions and the data-question
answerer returns a canned DataAnswer. No LLM, no database.
"""

from pathlib import Path
from typing import Any

import pytest
from langchain_core.exceptions import OutputParserException
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage

from shopmate.agents.routing_check import load_examples
from shopmate.agents.sql_flow import DataAnswer, ModelUnavailableError
from shopmate.agents.staff_router import (
    FALLBACK_ROUTE,
    INVOICE_REPLY_AR,
    INVOICE_REPLY_EN,
    OTHER_REPLY_AR,
    OTHER_REPLY_EN,
    PROMPT_EXAMPLES,
    ROUTES,
    RouteDecision,
    StaffReply,
    answer_staff_message,
    classify_message,
    router_prompt,
)
from shopmate.analytics.chart_spec import TABLE_ONLY

EXAMPLES_FILE = Path(__file__).resolve().parents[2] / "evals" / "staff_routing_set.json"

DATA_ANSWER = DataAnswer(
    status="answered",
    answer="Revenue in October was 33,641.500 JOD.",
    sql="SELECT 1",
    columns=("revenue_jod",),
    rows=(("33641.500",),),
    chart=TABLE_ONLY,
    attempts=1,
    errors=(),
)


class ScriptedRouter:
    """Stands in for the lite model: returns scripted decisions, records prompts."""

    def __init__(self, *replies: Any) -> None:
        self.replies = list(replies)
        self.received: list[list[BaseMessage]] = []

    def with_structured_output(self, schema: Any, **kwargs: Any) -> "ScriptedRouter":
        assert schema is RouteDecision
        return self

    def invoke(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> Any:
        self.received.append(list(messages))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


class FakeDataAnswerer:
    """Stands in for the SQL flow: records the questions it was asked."""

    def __init__(self) -> None:
        self.questions: list[str] = []

    def __call__(self, question: str) -> DataAnswer:
        self.questions.append(question)
        return DATA_ANSWER


def decides(route: str) -> ScriptedRouter:
    return ScriptedRouter(RouteDecision(route=route))  # type: ignore[arg-type]


def ask(router: ScriptedRouter, message: str, answerer: FakeDataAnswerer) -> StaffReply:
    return answer_staff_message(message, router, answerer)  # type: ignore[arg-type]


# --- Each route goes to the right place ------------------------------------------------


def test_a_data_question_runs_the_sql_flow() -> None:
    answerer = FakeDataAnswerer()

    reply = ask(decides("data_question"), "What was our revenue in October?", answerer)

    assert reply == StaffReply(route="data_question", answer=DATA_ANSWER.answer, data=DATA_ANSWER)
    assert answerer.questions == ["What was our revenue in October?"]


def test_an_invoice_task_gets_the_upload_instructions_and_no_sql() -> None:
    answerer = FakeDataAnswerer()

    reply = ask(decides("invoice_task"), "I need to enter a supplier invoice.", answerer)

    assert reply == StaffReply(route="invoice_task", answer=INVOICE_REPLY_EN, data=None)
    assert answerer.questions == []


def test_other_gets_the_fixed_reply_and_no_sql() -> None:
    answerer = FakeDataAnswerer()

    reply = ask(decides("other"), "Delete order 1042.", answerer)

    assert reply == StaffReply(route="other", answer=OTHER_REPLY_EN, data=None)
    assert answerer.questions == []


@pytest.mark.parametrize(
    ("route", "arabic_reply"),
    [("invoice_task", INVOICE_REPLY_AR), ("other", OTHER_REPLY_AR)],
)
def test_fixed_replies_are_in_arabic_for_an_arabic_message(route: str, arabic_reply: str) -> None:
    reply = ask(decides(route), "بدي مساعدة بموضوع الفاتورة", FakeDataAnswerer())

    assert reply.answer == arabic_reply


# --- When the router fails -------------------------------------------------------------


@pytest.mark.parametrize("bad_reply", [OutputParserException("not JSON"), {"route": "sql"}])
def test_an_unreadable_router_reply_falls_back_to_a_data_question(bad_reply: Any) -> None:
    answerer = FakeDataAnswerer()

    reply = ask(ScriptedRouter(bad_reply), "Revenue by city?", answerer)

    assert FALLBACK_ROUTE == "data_question"
    assert reply.route == FALLBACK_ROUTE
    assert answerer.questions == ["Revenue by city?"]


def test_classify_message_returns_none_for_an_unreadable_reply() -> None:
    router = ScriptedRouter(OutputParserException("not JSON"))

    assert classify_message("Revenue by city?", router) is None  # type: ignore[arg-type]


def test_an_unreachable_router_model_is_an_error_and_runs_nothing() -> None:
    answerer = FakeDataAnswerer()

    with pytest.raises(ModelUnavailableError):
        ask(ScriptedRouter(TimeoutError("429 rate limit")), "Revenue by city?", answerer)
    assert answerer.questions == []


# --- What the routing model sees -------------------------------------------------------


def test_the_router_gets_the_rules_then_the_message() -> None:
    router = decides("other")

    ask(router, "Write me a poem.", FakeDataAnswerer())

    system, message = router.received[0]
    assert isinstance(system, SystemMessage)
    assert all(f"- {route}:" in system.text for route in ROUTES)
    assert isinstance(message, HumanMessage)
    assert message.text == "Write me a poem."


def test_prompt_examples_cover_every_route() -> None:
    assert {route for _, route in PROMPT_EXAMPLES} == set(ROUTES)
    assert all(f'"{message}" -> {route}' in router_prompt() for message, route in PROMPT_EXAMPLES)


def test_no_eval_message_is_in_the_router_prompt() -> None:
    # Otherwise the eval would score answers the model was already given.
    prompt = router_prompt()

    for example in load_examples(EXAMPLES_FILE):
        assert example.message not in prompt, example.id
