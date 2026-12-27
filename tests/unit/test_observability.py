"""Unit tests for record_usage(): counting model calls and tokens with fake models."""

from fake_models import call, scripted
from fake_store import CHUNK, HALA, FakeBackend
from langchain_core.messages import AIMessage

from shopmate.agents.customer_agent import run_customer_agent
from shopmate.observability import ModelUsage, record_usage
from shopmate.rag.store import RetrievedChunk
from shopmate.tools.customer_tools import build_customer_tools


def reply(text: str, input_tokens: int, output_tokens: int, thinking: int = 0) -> AIMessage:
    """A model reply carrying usage metadata, like the real Gemini client adds."""
    usage = {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": input_tokens + output_tokens,
    }
    if thinking:
        usage["output_token_details"] = {"reasoning": thinking}
    return AIMessage(content=text, usage_metadata=usage)


def test_a_call_inside_the_block_is_counted() -> None:
    model = scripted(reply("Hi!", input_tokens=10, output_tokens=4))

    with record_usage() as recorder:
        model.invoke("Hello")

    assert recorder.usage() == ModelUsage(
        model_calls=1, input_tokens=10, output_tokens=4, thinking_tokens=0
    )


def test_thinking_tokens_are_counted_as_their_own_part_of_the_output() -> None:
    model = scripted(reply("Hi!", input_tokens=10, output_tokens=30, thinking=26))

    with record_usage() as recorder:
        model.invoke("Hello")

    assert recorder.usage().output_tokens == 30
    assert recorder.usage().thinking_tokens == 26


def test_a_reply_without_usage_metadata_still_counts_as_a_call() -> None:
    model = scripted(AIMessage(content="Hi!"))

    with record_usage() as recorder:
        model.invoke("Hello")

    assert recorder.usage() == ModelUsage(1, 0, 0, 0)


def test_calls_outside_the_block_are_not_counted() -> None:
    model = scripted(reply("one", 5, 1), reply("two", 7, 2), reply("three", 9, 3))

    model.invoke("before")
    with record_usage() as recorder:
        model.invoke("inside")
    model.invoke("after")

    assert recorder.usage() == ModelUsage(1, 7, 2, 0)


def test_two_blocks_count_separately() -> None:
    model = scripted(reply("one", 5, 1), reply("two", 7, 2))

    with record_usage() as first:
        model.invoke("a")
    with record_usage() as second:
        model.invoke("b")

    assert first.usage().input_tokens == 5
    assert second.usage().input_tokens == 7


class TranslatingBackend(FakeBackend):
    """Its search calls another model first, like the real Arabic query translation."""

    def __init__(self) -> None:
        super().__init__()
        self.translator = scripted(reply("return window", input_tokens=50, output_tokens=3))

    def search_policies(self, query: str) -> list[RetrievedChunk]:
        self.translator.invoke(query)
        return [CHUNK]


def test_calls_inside_the_agent_graph_and_inside_a_tool_are_all_counted() -> None:
    """The point of the hook: nothing is passed along, yet every call is seen, including
    the one made inside a tool that runs inside a LangGraph node."""
    asks_for_search = AIMessage(
        content="",
        tool_calls=[call("search_policies", {"query": "return window"})],
        usage_metadata={"input_tokens": 200, "output_tokens": 10, "total_tokens": 210},
    )
    agent_model = scripted(
        asks_for_search,
        reply("You can return within 14 days [returns.md].", input_tokens=300, output_tokens=20),
    )
    tools = build_customer_tools(HALA, TranslatingBackend().as_backend())

    with record_usage() as recorder:
        answer = run_customer_agent("How long do I have to return?", agent_model, tools)

    assert answer.answered
    assert recorder.usage() == ModelUsage(
        model_calls=3, input_tokens=200 + 50 + 300, output_tokens=10 + 3 + 20, thinking_tokens=0
    )
