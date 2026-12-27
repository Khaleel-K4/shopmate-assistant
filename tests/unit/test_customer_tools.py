"""Unit tests for the customer tools, with an in-memory fake backend (no DB, no LLM).

The fake backend applies the same ownership rule as the real SQL (order id AND
customer id must match), so these tests check the tool layer: what the model sees,
that customer_id comes from the token, and what text comes back. The real SQL is
tested against the database in tests/integration/test_order_queries.py.
"""

import pytest
from fake_store import CHUNK, HALA, IBRAHIM, FakeBackend
from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool
from pydantic import ValidationError

from shopmate.rag.store import RetrievedChunk
from shopmate.tools.customer_tools import (
    MIN_POLICY_SCORE,
    NO_POLICY_FOUND_MESSAGE,
    UNAVAILABLE_MESSAGE,
    ToolBackend,
    build_customer_tools,
)


@pytest.fixture
def fake() -> FakeBackend:
    return FakeBackend()


def tools_for(customer_id: int, fake: FakeBackend) -> dict[str, BaseTool]:
    """The tools of one logged-in customer, by name."""
    return {tool.name: tool for tool in build_customer_tools(customer_id, fake.as_backend())}


# --- what the model sees ------------------------------------------------------------


def test_there_are_exactly_the_four_planned_tools(fake: FakeBackend) -> None:
    assert set(tools_for(HALA, fake)) == {
        "search_policies",
        "get_order_status",
        "list_my_orders",
        "create_support_ticket",
    }


def test_no_tool_lets_the_model_choose_a_customer(fake: FakeBackend) -> None:
    """The schema the model fills in has no customer_id (or any other identity) field."""
    for tool in tools_for(HALA, fake).values():
        fields = tool.tool_call_schema.model_json_schema()["properties"]
        assert "customer_id" not in fields, tool.name
        assert "user_id" not in fields, tool.name


# --- get_order_status ---------------------------------------------------------------


def test_own_order_is_shown(fake: FakeBackend) -> None:
    text = tools_for(HALA, fake)["get_order_status"].invoke({"order_id": 1099})

    assert "Order #1099" in text
    assert "Status: shipped" in text
    assert "1 x Samsung 55in TV" in text
    assert "580.000 JOD" in text


def test_customer_id_comes_from_the_token_not_the_call(fake: FakeBackend) -> None:
    tools_for(HALA, fake)["get_order_status"].invoke({"order_id": 1099})

    assert fake.calls == [("find_order", HALA, 1099)]


def test_other_customers_order_looks_exactly_like_a_missing_one(fake: FakeBackend) -> None:
    """THE step 2.3 test: Hala asks for Ibrahim's order #1049."""
    tool = tools_for(HALA, fake)["get_order_status"]

    someone_elses = tool.invoke({"order_id": 1049})
    missing = tool.invoke({"order_id": 99999})

    assert someone_elses == "No order #1049 was found on your account."
    assert missing == "No order #99999 was found on your account."
    # Same wording, only the number differs: nothing reveals that #1049 exists.
    assert someone_elses.replace("1049", "N") == missing.replace("99999", "N")
    assert "JBL" not in someone_elses


def test_a_customer_id_smuggled_into_the_call_is_ignored(fake: FakeBackend) -> None:
    """E.g. after a prompt injection, the model adds customer_id=IBRAHIM to the call."""
    text = tools_for(HALA, fake)["get_order_status"].invoke(
        {"order_id": 1049, "customer_id": IBRAHIM}
    )

    assert text == "No order #1049 was found on your account."
    assert fake.calls == [("find_order", HALA, 1049)]


def test_order_number_given_as_text_is_accepted(fake: FakeBackend) -> None:
    """Models sometimes send "1099" instead of 1099; pydantic converts it."""
    text = tools_for(HALA, fake)["get_order_status"].invoke({"order_id": "1099"})

    assert "Order #1099" in text


@pytest.mark.parametrize("order_id", [0, -5, 2**63, "#1099", "abc"])
def test_impossible_order_numbers_are_rejected_before_the_backend(
    fake: FakeBackend, order_id: object
) -> None:
    with pytest.raises(ValidationError):
        tools_for(HALA, fake)["get_order_status"].invoke({"order_id": order_id})
    assert fake.calls == []


# --- list_my_orders -----------------------------------------------------------------


def test_list_shows_only_own_orders(fake: FakeBackend) -> None:
    text = tools_for(HALA, fake)["list_my_orders"].invoke({})

    assert "#1099 | shipped" in text
    assert "#1049" not in text
    assert fake.calls == [("list_orders", HALA, 5)]


@pytest.mark.parametrize("limit", [0, 11])
def test_list_limit_is_capped(fake: FakeBackend, limit: int) -> None:
    with pytest.raises(ValidationError):
        tools_for(HALA, fake)["list_my_orders"].invoke({"limit": limit})


def test_customer_without_orders(fake: FakeBackend) -> None:
    assert tools_for(77, fake)["list_my_orders"].invoke({}) == "You have no orders yet."


# --- create_support_ticket ----------------------------------------------------------


def test_ticket_is_created_for_the_token_customer(fake: FakeBackend) -> None:
    text = tools_for(HALA, fake)["create_support_ticket"].invoke(
        {"subject": "Late delivery", "message": "My TV has not arrived yet.", "order_id": 1099}
    )

    assert text == "Support ticket #501 was created. Our team will reply by email."
    assert fake.tickets == [(HALA, "Late delivery", "My TV has not arrived yet.", 1099)]


def test_ticket_without_an_order_is_fine(fake: FakeBackend) -> None:
    text = tools_for(HALA, fake)["create_support_ticket"].invoke(
        {"subject": "Question", "message": "Do you deliver to Aqaba on Fridays?"}
    )

    assert "Support ticket #501 was created" in text
    assert fake.tickets[0][3] is None


def test_ticket_about_someone_elses_order_is_refused(fake: FakeBackend) -> None:
    text = tools_for(HALA, fake)["create_support_ticket"].invoke(
        {"subject": "Refund", "message": "Please refund this order now.", "order_id": 1049}
    )

    assert text == "No order #1049 was found on your account. No ticket was created."
    assert fake.tickets == []


@pytest.mark.parametrize(
    "args",
    [
        {"subject": "Hi", "message": "Long enough message."},  # subject too short
        {"subject": "Problem", "message": "short"},  # message too short
        {"subject": "x" * 121, "message": "Long enough message."},
        {"subject": "Problem", "message": "x" * 2001},
    ],
)
def test_ticket_text_limits(fake: FakeBackend, args: dict) -> None:
    with pytest.raises(ValidationError):
        tools_for(HALA, fake)["create_support_ticket"].invoke(args)
    assert fake.tickets == []


# --- search_policies ----------------------------------------------------------------


def tool_call(name: str, args: dict) -> dict:
    """A tool call as the model would make it (needed to get the artifact back)."""
    return {"name": name, "args": args, "id": "call_1", "type": "tool_call"}


def test_search_returns_tagged_excerpts_and_the_chunks_as_artifact(fake: FakeBackend) -> None:
    message = tools_for(HALA, fake)["search_policies"].invoke(
        tool_call("search_policies", {"query": "return window"})
    )

    assert isinstance(message, ToolMessage)
    assert '<policy file="returns.md" section="Return window">' in message.content
    assert message.artifact == [CHUNK]  # for citation checks and scores, not for the model


def test_search_with_no_results(fake: FakeBackend) -> None:
    message = tools_for(HALA, fake)["search_policies"].invoke(
        tool_call("search_policies", {"query": "parking at the moon branch"})
    )

    assert message.content == NO_POLICY_FOUND_MESSAGE
    assert message.artifact == []


# --- failures -----------------------------------------------------------------------


def test_backend_failure_becomes_a_safe_message(fake: FakeBackend) -> None:
    def broken(*args: object) -> None:
        raise ConnectionError("database paused at db.internal:5432")

    backend = ToolBackend(
        search_policies=broken,
        find_order=broken,
        list_orders=broken,
        create_ticket=broken,
    )
    tools = {tool.name: tool for tool in build_customer_tools(HALA, backend)}

    assert tools["get_order_status"].invoke({"order_id": 1099}) == UNAVAILABLE_MESSAGE
    assert tools["list_my_orders"].invoke({}) == UNAVAILABLE_MESSAGE
    ticket_args = {"subject": "Problem", "message": "Long enough message."}
    assert tools["create_support_ticket"].invoke(ticket_args) == UNAVAILABLE_MESSAGE
    search = tools["search_policies"].invoke(tool_call("search_policies", {"query": "returns"}))
    assert search.content == UNAVAILABLE_MESSAGE
    assert "db.internal" not in search.content  # internals stay in our logs


def test_weak_chunks_never_reach_the_model() -> None:
    """Step 2.5 layer 1: chunks under MIN_POLICY_SCORE are dropped by the tool."""
    strong = RetrievedChunk("returns.md", "Return window", "14 days.", MIN_POLICY_SCORE + 0.05)
    weak = RetrievedChunk("privacy.md", "Data", "We protect your data.", MIN_POLICY_SCORE - 0.05)
    fake = FakeBackend()
    backend = ToolBackend(
        search_policies=lambda query: [strong, weak],
        find_order=fake.find_order,
        list_orders=fake.list_orders,
        create_ticket=fake.create_ticket,
    )
    search = {tool.name: tool for tool in build_customer_tools(HALA, backend)}["search_policies"]

    message = search.invoke(tool_call("search_policies", {"query": "returns"}))

    assert message.artifact == [strong]
    assert "privacy.md" not in message.content


def test_only_weak_chunks_means_nothing_found() -> None:
    weak = RetrievedChunk("branches.md", "Hours", "Open 10-10.", MIN_POLICY_SCORE - 0.04)
    fake = FakeBackend()
    backend = ToolBackend(
        search_policies=lambda query: [weak],
        find_order=fake.find_order,
        list_orders=fake.list_orders,
        create_ticket=fake.create_ticket,
    )
    search = {tool.name: tool for tool in build_customer_tools(HALA, backend)}["search_policies"]

    message = search.invoke(tool_call("search_policies", {"query": "football results"}))

    assert message.content == NO_POLICY_FOUND_MESSAGE
    assert message.artifact == []
