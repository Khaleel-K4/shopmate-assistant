"""A fake Langfuse for the tracing tests: records what would have been sent, sends nothing.

install_fake_tracing() turns tracing on inside one test by replacing the three things
observability.py gets from Langfuse: the client, the LangChain handler and
propagate_attributes (which sets the trace's user and session).
"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

import pytest
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.outputs import LLMResult

from shopmate import observability


class FakeSpan:
    def __init__(self) -> None:
        self.updates: list[dict[str, Any]] = []

    def update(self, **kwargs: Any) -> None:
        self.updates.append(kwargs)


class FakeLangfuse:
    def __init__(self, fail_to_start: bool = False) -> None:
        self.fail_to_start = fail_to_start
        self.started: list[dict[str, Any]] = []
        self.span = FakeSpan()
        self.flushes = 0

    @contextmanager
    def start_as_current_observation(self, **kwargs: Any) -> Iterator[FakeSpan]:
        if self.fail_to_start:
            raise RuntimeError("401: invalid Langfuse keys")
        self.started.append(kwargs)
        yield self.span

    def get_current_trace_id(self) -> str:
        return "trace-123"

    def get_trace_url(self, *, trace_id: str) -> str:
        return f"https://langfuse.example/trace/{trace_id}"

    def flush(self) -> None:
        self.flushes += 1


class RecordingHandler(BaseCallbackHandler):
    """Stands in for Langfuse's LangChain handler: counts the model calls it sees."""

    def __init__(self) -> None:
        super().__init__()
        self.model_calls = 0

    def on_llm_end(self, response: LLMResult, **kwargs: Any) -> None:
        self.model_calls += 1


@dataclass
class FakeTracing:
    client: FakeLangfuse
    handler: RecordingHandler = field(default_factory=RecordingHandler)
    attributes: list[dict[str, Any]] = field(default_factory=list)


def install_fake_tracing(
    monkeypatch: pytest.MonkeyPatch, fail_to_start: bool = False
) -> FakeTracing:
    tracing = FakeTracing(FakeLangfuse(fail_to_start))

    @contextmanager
    def fake_propagate_attributes(**kwargs: Any) -> Iterator[None]:
        tracing.attributes.append(kwargs)
        yield

    monkeypatch.setattr(observability, "get_tracing_client", lambda: tracing.client)
    monkeypatch.setattr(observability, "make_langchain_handler", lambda: tracing.handler)
    monkeypatch.setattr(observability, "propagate_attributes", fake_propagate_attributes)
    return tracing
