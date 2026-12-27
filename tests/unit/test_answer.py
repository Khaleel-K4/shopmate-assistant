"""Unit tests for the RAG answer step. The LLM is always a fake (free, fast, deterministic)."""

from typing import Any

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage

from shopmate.rag.answer import (
    FALLBACK_ANSWER_AR,
    FALLBACK_ANSWER_EN,
    NO_ANSWER_MARKER,
    answer_question,
    build_messages,
    clean_citations,
)
from shopmate.rag.language import is_arabic
from shopmate.rag.store import RetrievedChunk

CHUNKS = [
    RetrievedChunk(
        "returns.md",
        "Return window",
        "Returns and Refunds Policy > Return window\nYou can return within 14 days.",
        0.87,
    ),
    RetrievedChunk(
        "shipping.md",
        "Delivery fee",
        "Delivery and Shipping Policy > Delivery fee\nDelivery is free.",
        0.81,
    ),
]


class RecordingFakeModel(GenericFakeChatModel):
    """A fake chat model that also remembers the messages it was sent."""

    received: list[BaseMessage] = []

    def invoke(self, messages: Any, *args: Any, **kwargs: Any) -> AIMessage:
        self.received = list(messages)
        return super().invoke(messages, *args, **kwargs)


def fake_model(reply: str) -> RecordingFakeModel:
    return RecordingFakeModel(messages=iter([AIMessage(content=reply)]))


# --- prompt assembly ---------------------------------------------------------------


def test_wide_brackets_still_require_a_retrieved_source() -> None:
    text, citations = clean_citations("A 【returns.md】 B 【fake.md】", {"returns.md"})
    assert citations == ["returns.md"]
    assert "[returns.md]" in text and "fake" not in text


def test_prompt_has_rules_then_excerpts_then_question() -> None:
    system, user = build_messages("How long can I return?", CHUNKS)

    assert isinstance(system, SystemMessage)
    assert isinstance(user, HumanMessage)
    assert "ONLY the policy excerpts" in system.content
    assert "[returns.md]" in system.content  # shows the citation format
    assert NO_ANSWER_MARKER in system.content
    assert "language named on the last line" in system.content
    assert '<policy file="returns.md" section="Return window">' in user.content
    assert "You can return within 14 days." in user.content
    assert user.content.endswith("Customer question: How long can I return?\n\nReply in English.")


def test_arabic_question_asks_for_an_arabic_reply() -> None:
    _, user = build_messages("كم يوماً لدي لإرجاع منتج؟", CHUNKS)

    assert user.content.endswith("Reply in Modern Standard Arabic.")


def test_informal_arabic_with_a_brand_name_asks_for_standard_arabic() -> None:
    _, user = build_messages("قديش الكفالة على ايفون iPhone؟", CHUNKS)

    assert user.content.endswith("Reply in Modern Standard Arabic.")


def test_english_question_never_asks_for_arabic() -> None:
    """The step 2.2 bug: an English question got an Arabic answer."""
    _, user = build_messages("How many days do I have to return a product?", CHUNKS)

    assert user.content.endswith("Reply in English.")
    assert "Reply in Modern Standard Arabic" not in user.content


def test_excerpts_keep_retrieval_order() -> None:
    _, user = build_messages("q", CHUNKS)

    assert user.content.index("returns.md") < user.content.index("shipping.md")


def test_the_model_receives_the_assembled_prompt() -> None:
    model = fake_model("Within 14 days [returns.md].")

    answer_question("How long can I return?", CHUNKS, model)

    assert model.received == build_messages("How long can I return?", CHUNKS)


# --- citations ---------------------------------------------------------------------


def test_answer_with_citations() -> None:
    model = fake_model("You have 14 days [returns.md]. Delivery is free [shipping.md].")

    result = answer_question("Returns?", CHUNKS, model)

    assert result.answered is True
    assert result.citations == ["returns.md", "shipping.md"]
    assert result.answer == "You have 14 days [returns.md]. Delivery is free [shipping.md]."


def test_repeated_citation_is_listed_once() -> None:
    _, citations = clean_citations("A [returns.md]. B [returns.md].", {"returns.md"})

    assert citations == ["returns.md"]


def test_invented_citation_is_removed() -> None:
    text, citations = clean_citations(
        "You have 14 days [returns.md]. Gift cards never expire [giftcards.md].",
        {"returns.md"},
    )

    assert citations == ["returns.md"]
    assert text == "You have 14 days [returns.md]. Gift cards never expire."


# --- "I don't know" path -------------------------------------------------------------


def test_no_answer_marker_gives_fallback_in_english() -> None:
    result = answer_question("Do you sell cars?", CHUNKS, fake_model(NO_ANSWER_MARKER))

    assert result.answered is False
    assert result.answer == FALLBACK_ANSWER_EN
    assert result.citations == []


def test_no_answer_marker_gives_fallback_in_arabic() -> None:
    result = answer_question("هل تبيعون سيارات؟", CHUNKS, fake_model(NO_ANSWER_MARKER))

    assert result.answered is False
    assert result.answer == FALLBACK_ANSWER_AR


def test_no_chunks_means_no_llm_call() -> None:
    model = fake_model("should not be used")

    result = answer_question("Anything?", [], model)

    assert result.answered is False
    assert model.received == []


def test_language_detection() -> None:
    assert is_arabic("كم يوماً لدي لإرجاع منتج؟")
    assert is_arabic("هل يوجد iPhone 16 لديكم؟")  # mixed, mostly Arabic
    assert not is_arabic("How long is the warranty?")
    assert not is_arabic("12345 ?")
