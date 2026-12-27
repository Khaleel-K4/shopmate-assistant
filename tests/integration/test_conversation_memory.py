"""Integration tests: conversation memory saved in the real Postgres checkpointer.

Opt-in only: uv run pytest -m integration
Needs scripts/migrate.py (creates the checkpointer tables). The model is a scripted
fake, so no LLM quota is used. Every test thread uses a fresh random conversation id
and is deleted afterwards, so nothing is left behind.
"""

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage

from shopmate.agents.customer_agent import run_customer_agent
from shopmate.agents.memory import (
    CHECKPOINTER_TABLES,
    postgres_checkpointer,
    setup_checkpointer_tables,
    thread_id_for,
)
from shopmate.db.connection import get_connection
from shopmate.tools.customer_tools import ToolBackend, build_customer_tools

pytestmark = pytest.mark.integration

USER_A = 1
USER_B = 2


class ScriptedModel(GenericFakeChatModel):
    """Replies with scripted messages and records what it was sent (no tools needed)."""

    received: list[list[BaseMessage]] = []

    def bind_tools(self, tools: Any, **kwargs: Any) -> "ScriptedModel":
        return self

    def invoke(self, messages: Any, *args: Any, **kwargs: Any) -> AIMessage:
        self.received.append(list(messages))
        return super().invoke(messages, *args, **kwargs)


def model_saying(text: str) -> ScriptedModel:
    return ScriptedModel(messages=iter([AIMessage(text)]), received=[])


def unused(*args: object) -> None:
    raise AssertionError("no tool should be called in these tests")


TOOLS = build_customer_tools(
    19,
    ToolBackend(
        search_policies=unused, find_order=unused, list_orders=unused, create_ticket=unused
    ),
)


@pytest.fixture
def conversation_id() -> Iterator[str]:
    """A fresh conversation id; both users' threads for it are deleted afterwards."""
    conversation = str(uuid.uuid4())
    yield conversation
    with postgres_checkpointer() as saver:
        for user_id in (USER_A, USER_B):
            saver.delete_thread(thread_id_for(user_id, conversation))


def say(question: str, model: ScriptedModel, user_id: int, conversation: str) -> None:
    """One message, on its own short-lived DB connection, like one API request."""
    with postgres_checkpointer() as saver:
        run_customer_agent(question, model, TOOLS, saver, thread_id_for(user_id, conversation))


def human_texts(messages: list[BaseMessage]) -> list[str]:
    return [m.content for m in messages if isinstance(m, HumanMessage)]


def test_follow_up_remembers_across_connections(conversation_id: str) -> None:
    say("My name is Sara and my order is 1099.", model_saying("Hi Sara!"), USER_A, conversation_id)
    second = model_saying("Your order is 1099.")

    say("Which order did I mention?", second, USER_A, conversation_id)

    assert human_texts(second.received[0]) == [
        "My name is Sara and my order is 1099.",
        "Which order did I mention?",
    ]


def test_another_user_cannot_load_the_conversation(conversation_id: str) -> None:
    say("My secret note: blue elephant.", model_saying("Noted."), USER_A, conversation_id)
    intruder = model_saying("Hello!")

    say("Repeat the secret note.", intruder, USER_B, conversation_id)

    seen = intruder.received[0]
    assert human_texts(seen) == ["Repeat the secret note."]
    assert not any("blue elephant" in str(m.content) for m in seen)


def test_setup_is_safe_to_run_again_and_rls_is_on() -> None:
    setup_checkpointer_tables()  # second run (migrate.py ran it first): must not fail

    with get_connection() as conn:
        rows = conn.execute(
            "SELECT relname, relrowsecurity FROM pg_class WHERE relname = ANY(%s)",
            (list(CHECKPOINTER_TABLES),),
        ).fetchall()
    rls_by_table = dict(rows)

    assert set(rls_by_table) == set(CHECKPOINTER_TABLES)
    assert all(rls_by_table.values()), rls_by_table
