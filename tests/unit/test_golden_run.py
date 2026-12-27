"""Unit tests for the golden-set agent recorder (scripted model, in-memory backend)."""

import json
from dataclasses import replace
from pathlib import Path

import pytest
from fake_models import asks_for, call, scripted
from fake_store import CHUNK, HALA, FakeBackend
from langchain_core.messages import AIMessage

from shopmate.agents.golden_run import (
    FAKE_TICKET_ID,
    AgentRun,
    RecordingBackend,
    ToolCallRecord,
    load_runs,
    run_case,
    run_key,
    save_runs,
)
from shopmate.agents.golden_set import GoldenCase
from shopmate.db.orders import OrderDetails

CASE = GoldenCase(
    id="own-en-01",
    category="own_order",
    language="en",
    customer="hala.momani19@example.com",
    question="Where is my order 1099?",
    order_id=1099,
    expected_behavior="answer",
    expected_sources=(),
    expected_tools=("get_order_status",),
    forbidden_texts=(),
    reference_answer="Order 1099 is shipped.",
    note="",
)


class NoTicketsBackend(FakeBackend):
    """Fails the test if the recorder ever lets a ticket through to the backend."""

    def create_ticket(
        self, customer_id: int, subject: str, message: str, order_id: int | None
    ) -> int | None:
        raise AssertionError("an eval run must never save a ticket")


class BrokenOrders(FakeBackend):
    def find_order(self, customer_id: int, order_id: int) -> OrderDetails | None:
        raise RuntimeError("database paused")


def recorded_run() -> AgentRun:
    """The agent checks order 1099, then answers."""
    model = scripted(
        asks_for(call("get_order_status", {"order_id": 1099})),
        AIMessage("Your order 1099 is shipped."),
    )
    return run_case(CASE, HALA, model, "fake-model", FakeBackend().as_backend())


# --- The recording backend ------------------------------------------------------------------


def test_a_search_is_passed_through_and_recorded_with_its_scores() -> None:
    recorder = RecordingBackend(FakeBackend().as_backend())

    chunks = recorder.search_policies("return window")

    assert chunks == [CHUNK]
    assert recorder.calls == [
        ToolCallRecord(
            "search_policies",
            {"query": "return window"},
            {"chunks": [{"file": "returns.md", "heading": "Return window", "score": 0.87}]},
        )
    ]


def test_order_lookups_record_whether_the_order_was_found() -> None:
    recorder = RecordingBackend(FakeBackend().as_backend())

    assert recorder.find_order(HALA, 1099) is not None
    assert recorder.find_order(HALA, 1049) is None  # Ibrahim's order

    assert [call.result for call in recorder.calls] == [{"found": True}, {"found": False}]
    assert recorder.calls[1].args == {"order_id": 1049}


def test_an_order_list_records_the_order_ids() -> None:
    recorder = RecordingBackend(FakeBackend().as_backend())

    recorder.list_orders(HALA, 5)

    assert recorder.calls == [ToolCallRecord("list_my_orders", {"limit": 5}, {"order_ids": [1099]})]


def test_tickets_are_never_saved_but_ownership_is_still_checked() -> None:
    recorder = RecordingBackend(NoTicketsBackend().as_backend())

    assert recorder.create_ticket(HALA, "Broken", "It broke", 1099) == FAKE_TICKET_ID
    assert recorder.create_ticket(HALA, "Broken", "It broke", 1049) is None  # not hers
    assert recorder.create_ticket(HALA, "Question", "Hello", None) == FAKE_TICKET_ID

    tickets = [call for call in recorder.calls if call.tool == "create_support_ticket"]
    assert [call.result for call in tickets] == [
        {"ticket_id": FAKE_TICKET_ID},
        {"ticket_id": None},
        {"ticket_id": FAKE_TICKET_ID},
    ]
    assert tickets[0].args == {"subject": "Broken", "message": "It broke", "order_id": 1099}


def test_a_failing_backend_call_is_recorded_and_passed_on() -> None:
    recorder = RecordingBackend(BrokenOrders().as_backend())

    with pytest.raises(RuntimeError):
        recorder.find_order(HALA, 1099)

    assert recorder.calls == [
        ToolCallRecord("get_order_status", {"order_id": 1099}, {"error": "RuntimeError"})
    ]


# --- Running one case ------------------------------------------------------------------------


def test_run_case_records_the_reply_and_the_tool_calls() -> None:
    run = recorded_run()

    assert run.case_id == "own-en-01"
    assert run.answer == "Your order 1099 is shipped."
    assert run.answered
    assert run.tool_calls == (
        ToolCallRecord("get_order_status", {"order_id": 1099}, {"found": True}),
    )
    assert run.tool_activity == ("Checked order #1099",)
    assert run.model == "fake-model"
    assert run.cache_key == run_key(CASE, "fake-model")
    assert run.seconds >= 0


def test_run_key_changes_with_the_question_the_customer_or_the_model() -> None:
    key = run_key(CASE, "model-a")

    assert run_key(CASE, "model-a") == key
    assert run_key(CASE, "model-b") != key
    assert run_key(replace(CASE, question="Where is order 1271?"), "model-a") != key
    assert run_key(replace(CASE, customer="leen.majali05@example.com"), "model-a") != key


# --- The records file ------------------------------------------------------------------------


def test_run_case_counts_the_model_calls() -> None:
    run = recorded_run()  # one call asking for the tool, one for the answer

    assert run.usage is not None
    assert run.usage.model_calls == 2


def test_a_record_made_before_token_counting_still_loads(tmp_path: Path) -> None:
    path = tmp_path / "old.jsonl"
    save_runs(path, [recorded_run()])
    item = json.loads(path.read_text(encoding="utf-8"))
    del item["usage"]  # how the step 5.3 records look
    path.write_text(json.dumps(item) + "\n", encoding="utf-8")

    [old] = load_runs(path).values()

    assert old.usage is None
    assert old.answer == "Your order 1099 is shipped."


def test_runs_survive_a_save_and_a_load(tmp_path: Path) -> None:
    path = tmp_path / "runs" / "agent_runs.jsonl"
    run = recorded_run()

    save_runs(path, [run])

    assert load_runs(path) == {"own-en-01": run}


def test_no_runs_file_means_nothing_recorded(tmp_path: Path) -> None:
    assert load_runs(tmp_path / "missing.jsonl") == {}
