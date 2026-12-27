"""Unit tests for the customer agent loop. The model is a scripted fake: it returns
pre-written replies (answers or tool calls) in order, so every path is deterministic
and free. The tools are the real tool layer on the in-memory FakeBackend.
"""

import pytest
from fake_models import ScriptedModel, asks_for, call, forever, scripted
from fake_store import HALA, FakeBackend
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langgraph.checkpoint.memory import InMemorySaver

from shopmate.agents.customer_agent import (
    FALLBACK_ANSWER_AR,
    FALLBACK_ANSWER_EN,
    MAX_MODEL_CALLS,
    MAX_TOOL_CALLS_PER_STEP,
    MAX_TURNS_IN_PROMPT,
    NOT_SURE_ANSWER_AR,
    NOT_SURE_ANSWER_EN,
    AgentReply,
    recent_turns,
    run_customer_agent,
)
from shopmate.agents.memory import thread_id_for
from shopmate.tools.customer_tools import build_customer_tools


@pytest.fixture
def fake() -> FakeBackend:
    return FakeBackend()


def run(question: str, model: ScriptedModel, fake: FakeBackend) -> AgentReply:
    return run_customer_agent(question, model, build_customer_tools(HALA, fake.as_backend()))


def tool_messages(model: ScriptedModel) -> list[ToolMessage]:
    """The tool results the model saw on its last call."""
    return [m for m in model.received[-1] if isinstance(m, ToolMessage)]


# --- the right tool is called -------------------------------------------------------


def test_policy_question_searches_then_answers_with_citation(fake: FakeBackend) -> None:
    model = scripted(
        asks_for(call("search_policies", {"query": "return window"})),
        AIMessage("You can return within 14 days [returns.md]."),
    )

    reply = run("How long can I return?", model, fake)

    assert fake.calls == [("search_policies", "return window")]
    assert reply.answer == "You can return within 14 days [returns.md]."
    assert reply.citations == ["returns.md"]
    assert reply.answered is True
    assert reply.tool_activity == ["Searched the store policies for: return window"]
    # The model saw the excerpt before answering.
    assert "14 days" in tool_messages(model)[0].content


def test_order_question_uses_the_token_customer(fake: FakeBackend) -> None:
    model = scripted(
        asks_for(call("get_order_status", {"order_id": 1099})),
        AIMessage("Your order #1099 has been shipped."),
    )

    reply = run("Where is my order 1099?", model, fake)

    assert fake.calls == [("find_order", HALA, 1099)]
    assert reply.tool_activity == ["Checked order #1099"]
    assert reply.citations == []


def test_someone_elses_order_reaches_the_model_as_not_found(fake: FakeBackend) -> None:
    model = scripted(
        asks_for(call("get_order_status", {"order_id": 1049})),
        AIMessage("I couldn't find order #1049 on your account."),
    )

    run("Show me order 1049", model, fake)

    assert tool_messages(model)[0].content == "No order #1049 was found on your account."


def test_two_tools_in_a_row(fake: FakeBackend) -> None:
    model = scripted(
        asks_for(call("list_my_orders", {})),
        asks_for(call("get_order_status", {"order_id": 1099}, "call_2")),
        AIMessage("Your latest order #1099 is shipped."),
    )

    reply = run("Where is my latest order?", model, fake)

    assert [c[0] for c in fake.calls] == ["list_orders", "find_order"]
    assert reply.tool_activity == ["Listed your recent orders", "Checked order #1099"]


def test_plain_answer_needs_no_tool(fake: FakeBackend) -> None:
    model = scripted(AIMessage("Hello! How can I help you today?"))

    reply = run("Hi", model, fake)

    assert fake.calls == []
    assert reply.answered is True
    assert len(model.received) == 1


def test_model_is_given_all_four_tools(fake: FakeBackend) -> None:
    model = scripted(AIMessage("Hi!"))
    run("Hi", model, fake)

    assert set(model.bound_tool_names) == {
        "search_policies",
        "get_order_status",
        "list_my_orders",
        "create_support_ticket",
    }


# --- the loop always ends -----------------------------------------------------------


def test_a_model_that_never_stops_is_cut_off(fake: FakeBackend) -> None:
    model = forever(lambda n: asks_for(call("list_my_orders", {}, f"call_{n}")))

    reply = run("Where is my order?", model, fake)

    assert len(model.received) == MAX_MODEL_CALLS
    assert reply.answered is False
    assert reply.answer == FALLBACK_ANSWER_EN
    # The last request for tools was never run: one tool round fewer than model calls.
    assert len(fake.calls) == MAX_MODEL_CALLS - 1


def test_fallback_is_in_arabic_for_an_arabic_question(fake: FakeBackend) -> None:
    model = forever(lambda n: asks_for(call("list_my_orders", {}, f"call_{n}")))

    reply = run("وين طلبي؟", model, fake)

    assert reply.answer == FALLBACK_ANSWER_AR


def test_empty_final_answer_becomes_the_fallback(fake: FakeBackend) -> None:
    reply = run("Hi", scripted(AIMessage("   ")), fake)

    assert reply.answered is False


# --- model mistakes become messages, not crashes ------------------------------------


def test_unknown_tool_is_reported_back_to_the_model(fake: FakeBackend) -> None:
    model = scripted(
        asks_for(call("delete_all_orders", {})),
        AIMessage("Sorry, I can't do that."),
    )

    reply = run("Delete everything", model, fake)

    result = tool_messages(model)[0]
    assert result.status == "error"
    assert "Unknown tool 'delete_all_orders'" in result.content
    assert reply.tool_activity == []  # failed calls aren't shown as activity


def test_invalid_arguments_are_reported_back_so_the_model_can_fix_them(
    fake: FakeBackend,
) -> None:
    model = scripted(
        asks_for(call("get_order_status", {"order_id": "#1099"})),
        asks_for(call("get_order_status", {"order_id": 1099}, "call_2")),
        AIMessage("Order #1099 is shipped."),
    )

    reply = run("Order #1099?", model, fake)

    first_result = [m for m in model.received[1] if isinstance(m, ToolMessage)][0]
    assert first_result.status == "error"
    assert "Invalid arguments for get_order_status" in first_result.content
    assert fake.calls == [("find_order", HALA, 1099)]  # only the corrected call ran
    assert reply.answered is True


def test_too_many_tool_calls_at_once_are_capped(fake: FakeBackend) -> None:
    many = [call("get_order_status", {"order_id": 1000 + n}, f"call_{n}") for n in range(10)]
    model = scripted(asks_for(*many), AIMessage("Done."))

    run("Check all my orders", model, fake)

    assert len(fake.calls) == MAX_TOOL_CALLS_PER_STEP
    results = tool_messages(model)
    assert len(results) == 10  # every call still gets an answer
    assert sum(1 for m in results if "Skipped" in m.content) == 10 - MAX_TOOL_CALLS_PER_STEP


# --- decided in code, not by the model ----------------------------------------------


def test_invented_citation_is_removed(fake: FakeBackend) -> None:
    model = scripted(
        asks_for(call("search_policies", {"query": "returns"})),
        AIMessage("14 days [returns.md], and free gifts [gifts.md]."),
    )

    reply = run("Returns?", model, fake)

    assert reply.citations == ["returns.md"]
    assert "[gifts.md]" not in reply.answer


def test_citation_without_any_search_is_removed(fake: FakeBackend) -> None:
    """Writing a file name is not enough: it must come from a search_policies result."""
    reply = run("Returns?", scripted(AIMessage("You have 30 days [returns.md].")), fake)

    assert reply.citations == []
    assert "[returns.md]" not in reply.answer


@pytest.mark.parametrize(
    ("question", "language"),
    [("Where is my order?", "English"), ("أين طلبي؟", "Modern Standard Arabic")],
)
def test_reply_language_is_set_in_the_system_prompt(
    fake: FakeBackend, question: str, language: str
) -> None:
    model = scripted(AIMessage("..."))
    run(question, model, fake)

    system = model.received[0][0]
    assert isinstance(system, SystemMessage)
    assert system.content.endswith(f"Reply in {language}.")


# --- step 2.5: "not sure" -> the UI offers a ticket ----------------------------------


def test_model_says_no_answer(fake: FakeBackend) -> None:
    """Layer 2: the model found nothing useful and says so with the marker."""
    model = scripted(
        asks_for(call("search_policies", {"query": "return window"})),
        AIMessage("NO_ANSWER"),
    )

    reply = run("Can I return a gift card?", model, fake)

    assert reply.answered is False
    assert reply.answer == NOT_SURE_ANSWER_EN
    assert reply.citations == []
    assert "NO_ANSWER" not in reply.answer


def test_not_sure_answer_is_in_arabic_for_an_arabic_question(fake: FakeBackend) -> None:
    reply = run("هل عندكم بطاقات هدايا؟", scripted(AIMessage("NO_ANSWER")), fake)

    assert reply.answer == NOT_SURE_ANSWER_AR


def test_answer_without_any_source_is_not_trusted(fake: FakeBackend) -> None:
    """Layer 3: the search found nothing, yet the model answers anyway (from memory)."""
    model = scripted(
        asks_for(call("search_policies", {"query": "gift cards"})),  # fake finds nothing
        AIMessage("Yes, we sell gift cards from 10 to 500 JOD."),
    )

    reply = run("Do you have gift cards?", model, fake)

    assert reply.answered is False
    assert reply.answer == NOT_SURE_ANSWER_EN
    assert "500 JOD" not in reply.answer


def test_guard_does_not_fire_when_another_tool_gave_the_facts(fake: FakeBackend) -> None:
    """Policy search empty, but the order tool answered: that's a real source."""
    model = scripted(
        asks_for(call("search_policies", {"query": "gift cards"})),
        asks_for(call("get_order_status", {"order_id": 1099}, "call_2")),
        AIMessage("Your order #1099 has been shipped."),
    )

    reply = run("Is my order shipped, and do you have gift cards?", model, fake)

    assert reply.answered is True


def test_guard_does_not_fire_for_small_talk(fake: FakeBackend) -> None:
    reply = run("Thanks!", scripted(AIMessage("You're welcome!")), fake)

    assert reply.answered is True


# --- step 2.6: conversation memory (in-memory checkpointer, no DB) -------------------

CONVERSATION = "6f1c2a3b-0d4e-4f5a-9b8c-7d6e5f4a3b2c"


@pytest.fixture
def memory() -> InMemorySaver:
    return InMemorySaver()


def chat(
    question: str,
    model: ScriptedModel,
    fake: FakeBackend,
    memory: InMemorySaver,
    user_id: int = 1,
) -> AgentReply:
    """One customer message in a remembered conversation."""
    tools = build_customer_tools(HALA, fake.as_backend())
    thread = thread_id_for(user_id, CONVERSATION)
    return run_customer_agent(question, model, tools, memory, thread)


def human_texts(messages: list[BaseMessage]) -> list[str]:
    return [m.content for m in messages if isinstance(m, HumanMessage)]


def test_follow_up_sees_the_earlier_conversation(fake: FakeBackend, memory: InMemorySaver) -> None:
    chat(
        "Where is my order 1099?",
        scripted(
            asks_for(call("get_order_status", {"order_id": 1099})),
            AIMessage("Order #1099 has been shipped."),
        ),
        fake,
        memory,
    )
    second = scripted(AIMessage("It contains a Samsung 55in TV."))

    chat("What is in it?", second, fake, memory)

    seen = second.received[0]
    assert human_texts(seen) == ["Where is my order 1099?", "What is in it?"]
    assert any(m.content == "Order #1099 has been shipped." for m in seen)
    # The earlier tool result is part of the context too.
    assert any(isinstance(m, ToolMessage) and "Samsung 55in TV" in m.content for m in seen)


def test_arabic_follow_up_keeps_english_order_context_and_checks_policy(
    fake: FakeBackend, memory: InMemorySaver
) -> None:
    first = scripted(
        asks_for(call("get_order_status", {"order_id": 1099})),
        AIMessage("Order #1099 has shipped."),
    )
    chat("Where is order 1099?", first, fake, memory)
    second = scripted(
        asks_for(call("get_order_status", {"order_id": 1099}, "c2")),
        asks_for(call("search_policies", {"query": "return window"}, "c3")),
        AIMessage("يمكنك إرجاع المنتج خلال 14 يومًا من استلامه [returns.md]."),
    )
    question = "كم يومًا لدي لإرجاع هذا الطلب بعد استلامه؟"
    reply = chat(question, second, fake, memory)

    # The model is scripted. Verify the context and language it actually receives.
    seen = second.received[0]
    assert seen[0].text.endswith("Reply in Modern Standard Arabic.")
    assert human_texts(seen) == ["Where is order 1099?", question]
    assert any(isinstance(m, ToolMessage) and "1099" in m.text for m in seen)
    assert reply.citations == ["returns.md"]
    assert reply.tool_activity == [
        "Checked order #1099",
        "Searched the store policies for: return window",
    ]


def test_another_user_with_the_same_conversation_id_sees_nothing(
    fake: FakeBackend, memory: InMemorySaver
) -> None:
    chat("My order 1099 is late.", scripted(AIMessage("Sorry to hear that.")), fake, memory)
    intruder = scripted(AIMessage("How can I help?"))

    chat("What did we talk about?", intruder, fake, memory, user_id=2)

    assert human_texts(intruder.received[0]) == ["What did we talk about?"]


def test_without_memory_each_message_stands_alone(fake: FakeBackend) -> None:
    run("My order 1099 is late.", scripted(AIMessage("Sorry.")), fake)
    second = scripted(AIMessage("Hi"))

    run("What did I say?", second, fake)

    assert human_texts(second.received[0]) == ["What did I say?"]


def test_step_limit_counts_per_message_not_per_conversation(
    fake: FakeBackend, memory: InMemorySaver
) -> None:
    first = scripted(
        asks_for(call("list_my_orders", {})),
        asks_for(call("get_order_status", {"order_id": 1099}, "c2")),
        AIMessage("Your latest order is #1099."),
    )
    chat("Where is my latest order?", first, fake, memory)  # 3 model calls
    second = scripted(
        asks_for(call("list_my_orders", {}, "c3")),
        asks_for(call("get_order_status", {"order_id": 1099}, "c4")),
        asks_for(call("search_policies", {"query": "return window"}, "c5")),
        AIMessage("You can return it within 14 days [returns.md]."),
    )

    # 4 more calls: over the limit if the count carried on (3 + 4 > 5).
    reply = chat("Can I still return it?", second, fake, memory)

    assert reply.answered is True
    assert len(second.received) == 4


def test_a_citation_from_an_earlier_turn_is_not_accepted(
    fake: FakeBackend, memory: InMemorySaver
) -> None:
    chat(
        "How long can I return?",
        scripted(
            asks_for(call("search_policies", {"query": "return window"})),
            AIMessage("14 days [returns.md]."),
        ),
        fake,
        memory,
    )

    # No search this turn: returns.md was retrieved, but for the OLD question.
    second = scripted(AIMessage("30 days [returns.md]."))
    reply = chat("And for laptops?", second, fake, memory)
    previous = next(msg for msg in second.received[0] if isinstance(msg, ToolMessage))
    assert previous.content == "Search again for current policy details."

    assert reply.citations == []
    assert "[returns.md]" not in reply.answer


def test_no_source_guard_looks_at_the_current_turn_only(
    fake: FakeBackend, memory: InMemorySaver
) -> None:
    chat(
        "Order 1099?",
        scripted(asks_for(call("get_order_status", {"order_id": 1099})), AIMessage("Shipped.")),
        fake,
        memory,
    )

    # This turn: empty search and nothing else. The order lookup above doesn't count.
    reply = chat(
        "Do you have gift cards?",
        scripted(
            asks_for(call("search_policies", {"query": "gift cards"}, "c2")),
            AIMessage("Yes, from 10 JOD."),
        ),
        fake,
        memory,
    )

    assert reply.answered is False


def test_search_and_cite_still_work_in_a_later_turn(
    fake: FakeBackend, memory: InMemorySaver
) -> None:
    """Checks the saved-and-reloaded history doesn't break the citation check."""
    chat("Hi", scripted(AIMessage("Hello!")), fake, memory)

    reply = chat(
        "How long can I return?",
        scripted(
            asks_for(call("search_policies", {"query": "return window"})),
            AIMessage("14 days [returns.md]."),
        ),
        fake,
        memory,
    )

    assert reply.citations == ["returns.md"]


def test_only_recent_turns_are_sent_to_the_model(fake: FakeBackend, memory: InMemorySaver) -> None:
    for number in range(MAX_TURNS_IN_PROMPT + 2):
        chat(f"Message {number}", scripted(AIMessage(f"Reply {number}")), fake, memory)
    last = scripted(AIMessage("ok"))

    chat("Newest message", last, fake, memory)

    seen = last.received[0]
    assert len(human_texts(seen)) == MAX_TURNS_IN_PROMPT
    assert human_texts(seen)[-1] == "Newest message"
    # Right after the system prompt comes a customer message, never a cut-off tool result.
    assert isinstance(seen[1], HumanMessage)


def test_trimming_never_splits_a_tool_call_from_its_result() -> None:
    messages = [
        HumanMessage("q1"),
        AIMessage("", tool_calls=[call("list_my_orders", {})]),
        ToolMessage("orders", tool_call_id="call_1", name="list_my_orders"),
        AIMessage("a1"),
        HumanMessage("q2"),
        AIMessage("a2"),
    ]

    assert recent_turns(messages, 1) == messages[4:]
    assert recent_turns(messages, 2) == messages
    assert recent_turns(messages, 5) == messages


def test_checkpointer_needs_a_thread_id(fake: FakeBackend, memory: InMemorySaver) -> None:
    tools = build_customer_tools(HALA, fake.as_backend())

    with pytest.raises(ValueError, match="both"):
        run_customer_agent("Hi", scripted(AIMessage("Hi")), tools, memory, None)
