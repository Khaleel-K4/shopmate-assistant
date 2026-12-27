"""Unit tests for Langfuse tracing (step 5.6) with a fake Langfuse: nothing is sent."""

import logging
from dataclasses import dataclass

import pytest
from fake_langfuse import install_fake_tracing
from fake_models import scripted
from langchain_core.messages import AIMessage, HumanMessage

from shopmate import observability
from shopmate.config import Settings
from shopmate.observability import (
    build_tracing_client,
    flush_traces,
    mask_personal_data,
    trace_request,
    trace_url,
)

REQUIRED = {
    "gemini_api_key": "test-key",
    "database_url": "postgresql://user:pw@localhost:5432/db",
    "jwt_secret_key": "test-jwt-key-" + "x" * 32,
}


@pytest.fixture(autouse=True)
def no_langfuse_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_BASE_URL"):
        monkeypatch.delenv(name, raising=False)


# --- Off unless configured --------------------------------------------------------------------


def test_tracing_is_forced_off_in_every_test() -> None:
    assert observability.get_tracing_client() is None  # tests/conftest.py


def test_no_client_is_built_without_both_keys() -> None:
    assert build_tracing_client(Settings(_env_file=None, **REQUIRED)) is None
    only_public = Settings(_env_file=None, langfuse_public_key="pk-lf-1", **REQUIRED)
    assert build_tracing_client(only_public) is None
    assert not only_public.tracing_configured
    both = Settings(
        _env_file=None, langfuse_public_key="pk-lf-1", langfuse_secret_key="sk-lf-1", **REQUIRED
    )
    assert both.tracing_configured


def test_when_off_trace_request_does_nothing_and_calls_still_work() -> None:
    model = scripted(AIMessage(content="Hi!"))

    with trace_request("chat", 7, session_id="conv-1", request_input="Hello") as trace:
        reply = model.invoke("Hello")
        trace.set_output(reply.text)

    assert reply.text == "Hi!"
    assert trace.trace_id is None
    assert trace_url(trace.trace_id) is None
    flush_traces()  # no client: nothing to do, no error


# --- On (fake Langfuse) -------------------------------------------------------------------------


def test_every_call_inside_the_block_reaches_langfuses_handler(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tracing = install_fake_tracing(monkeypatch)
    model = scripted(AIMessage(content="inside"), AIMessage(content="outside"))

    with trace_request("chat", 7, session_id="conv-1", request_input="Hello") as trace:
        model.invoke("Hello")
        trace.set_output("inside")
    model.invoke("after the block")

    assert tracing.handler.model_calls == 1
    assert tracing.client.started == [{"as_type": "span", "name": "chat", "input": "Hello"}]
    assert tracing.client.span.updates == [{"output": "inside"}]
    assert trace.trace_id == "trace-123"
    assert trace_url(trace.trace_id) == "https://langfuse.example/trace/trace-123"


def test_the_trace_user_is_the_numeric_user_id_and_the_session_the_conversation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tracing = install_fake_tracing(monkeypatch)

    with trace_request("chat", 7, session_id="conv-1"):
        pass

    assert tracing.attributes == [{"user_id": "7", "session_id": "conv-1", "trace_name": "chat"}]


def test_a_tracer_that_cannot_start_never_breaks_the_request(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    tracing = install_fake_tracing(monkeypatch, fail_to_start=True)
    model = scripted(AIMessage(content="Hi!"))

    with caplog.at_level(logging.WARNING), trace_request("chat", 7) as trace:
        reply = model.invoke("Hello")
        trace.set_output(reply.text)

    assert reply.text == "Hi!"
    assert trace.trace_id is None
    assert tracing.handler.model_calls == 0
    assert "the request runs untraced" in caplog.text


def test_errors_from_the_request_pass_through_and_tracing_stops_after(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tracing = install_fake_tracing(monkeypatch)
    model = scripted(AIMessage(content="after"))

    with pytest.raises(TimeoutError), trace_request("chat", 7):
        raise TimeoutError("the LLM did not answer")
    model.invoke("after the failed request")

    assert tracing.handler.model_calls == 0


def test_flush_sends_the_last_batch_when_tracing_is_on(monkeypatch: pytest.MonkeyPatch) -> None:
    tracing = install_fake_tracing(monkeypatch)

    flush_traces()

    assert tracing.client.flushes == 1


# --- Masking ------------------------------------------------------------------------------------


@dataclass
class Note:
    text: str


def test_emails_and_jordanian_mobiles_are_masked() -> None:
    text = "Mail hala.momani19@example.com or call 0791234567, +962 79 123 4567 or 00962781234567."

    assert mask_personal_data(data=text) == "Mail [email] or call [phone], [phone] or [phone]."


def test_order_numbers_totals_and_long_numbers_are_left_alone() -> None:
    text = "Order 1271 is shipped, total 868.840 JOD. Ref 10791234567123."

    assert mask_personal_data(data=text) == text


def test_masking_reaches_into_dicts_lists_messages_and_dataclasses() -> None:
    data = {
        "messages": [HumanMessage("My email is leen.majali05@example.com")],
        "notes": (Note("call 0771234567"),),
        "count": 3,
        "answered": True,
    }

    masked = mask_personal_data(data=data)

    assert masked["messages"][0]["content"] == "My email is [email]"
    assert masked["notes"] == [{"text": "call [phone]"}]
    assert masked["count"] == 3
    assert masked["answered"] is True
