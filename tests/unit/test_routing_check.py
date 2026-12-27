"""Unit tests for the staff-router eval's own logic (scripted model, no LLM)."""

import json
from pathlib import Path
from typing import Any

import pytest
from langchain_core.exceptions import OutputParserException

from shopmate.agents.routing_check import (
    RoutingExample,
    RoutingResult,
    check_example,
    format_report,
    load_examples,
    meets_target,
)
from shopmate.agents.staff_router import ROUTES, RouteDecision
from shopmate.rag.language import is_arabic

EXAMPLES_FILE = Path(__file__).resolve().parents[2] / "evals" / "staff_routing_set.json"

INVOICE_QUESTION = RoutingExample(
    id="t-review",
    language="en",
    message="Which invoices need review?",
    expected="data_question",
    note="",
)


class OneReplyRouter:
    """Stands in for the lite model with a single scripted reply."""

    def __init__(self, reply: Any) -> None:
        self.reply = reply

    def with_structured_output(self, schema: Any, **kwargs: Any) -> "OneReplyRouter":
        return self

    def invoke(self, messages: Any, *args: Any, **kwargs: Any) -> Any:
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def results(correct: int, wrong: int) -> list[RoutingResult]:
    """`correct` right choices and `wrong` wrong ones for INVOICE_QUESTION."""
    right = [RoutingResult(INVOICE_QUESTION, "data_question")] * correct
    return right + [RoutingResult(INVOICE_QUESTION, "invoice_task")] * wrong


# --- The labelled set ---------------------------------------------------------------------


def test_eval_file_has_the_planned_mix() -> None:
    examples = load_examples(EXAMPLES_FILE)

    assert len(examples) == 20
    assert len({e.id for e in examples}) == len(examples)
    assert len({e.message for e in examples}) == len(examples)
    assert sum(e.language == "ar" for e in examples) >= 8
    for route in ROUTES:
        assert sum(e.expected == route for e in examples) >= 5, route


def test_each_example_language_matches_its_text() -> None:
    for example in load_examples(EXAMPLES_FILE):
        assert is_arabic(example.message) == (example.language == "ar"), example.id


def test_an_unknown_route_label_is_refused(tmp_path: Path) -> None:
    item = {"id": "x", "language": "en", "message": "Hi", "expected_route": "sql"}
    path = tmp_path / "set.json"
    path.write_text(json.dumps({"examples": [item]}), encoding="utf-8")

    with pytest.raises(ValueError, match="unknown route 'sql'"):
        load_examples(path)


# --- Scoring --------------------------------------------------------------------------


def test_check_example_records_the_models_choice() -> None:
    router = OneReplyRouter(RouteDecision(route="invoice_task"))

    result = check_example(INVOICE_QUESTION, router)  # type: ignore[arg-type]

    assert result.chosen == "invoice_task"
    assert not result.correct


def test_an_unreadable_reply_counts_as_wrong() -> None:
    router = OneReplyRouter(OutputParserException("not JSON"))

    result = check_example(INVOICE_QUESTION, router)  # type: ignore[arg-type]

    assert result.chosen is None
    assert not result.correct


def test_the_target_is_18_of_20() -> None:
    assert meets_target(results(correct=18, wrong=2))
    assert not meets_target(results(correct=17, wrong=3))


def test_report_shows_score_matrix_and_mistakes() -> None:
    report = format_report(
        [*results(correct=1, wrong=1), RoutingResult(INVOICE_QUESTION, None)], "lite-model"
    )

    assert "Model: `lite-model`" in report
    assert "**1/3**" in report
    assert "NOT met" in report
    # Row data_question: 1 chosen as data_question, 1 as invoice_task, 0 other, 1 unreadable.
    assert "| data_question | 1 | 1 | 0 | 1 |" in report
    assert "| t-review | en | data_question | invoice_task | WRONG |" in report
    assert "| t-review | en | data_question | unreadable reply | WRONG |" in report
