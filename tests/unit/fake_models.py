"""A scripted fake chat model for agent tests, shared by several test files.

It returns pre-written replies (answers or tool calls) in order and records every
message list it was sent. The real model is never called: free, fast, deterministic.
"""

from collections.abc import Iterator
from typing import Any

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, BaseMessage


class ScriptedModel(GenericFakeChatModel):
    """Replies with the scripted messages in order and records what it was sent."""

    received: list[list[BaseMessage]] = []
    bound_tool_names: list[str] = []

    def bind_tools(self, tools: Any, **kwargs: Any) -> "ScriptedModel":
        # The real model sends the tool schemas to the API; the fake just notes them.
        self.bound_tool_names = [tool.name for tool in tools]
        return self

    def invoke(self, messages: Any, *args: Any, **kwargs: Any) -> AIMessage:
        self.received.append(list(messages))
        return super().invoke(messages, *args, **kwargs)


def scripted(*replies: AIMessage) -> ScriptedModel:
    return ScriptedModel(messages=iter(replies), received=[])


def forever(reply_factory: Any) -> ScriptedModel:
    """A model that never stops asking for tools."""

    def endless() -> Iterator[AIMessage]:
        number = 0
        while True:
            number += 1
            yield reply_factory(number)

    return ScriptedModel(messages=endless(), received=[])


def call(name: str, args: dict, call_id: str = "call_1") -> dict:
    """A tool call as the model would make it."""
    return {"name": name, "args": args, "id": call_id, "type": "tool_call"}


def asks_for(*calls: dict) -> AIMessage:
    """A model reply that asks for these tool calls instead of answering."""
    return AIMessage(content="", tool_calls=list(calls))
