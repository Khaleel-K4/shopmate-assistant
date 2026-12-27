"""Unit tests for translating Arabic questions before search. The LLM is a fake."""

from typing import Any

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, BaseMessage

from shopmate.rag.query_translation import (
    MAX_TRANSLATION_CHARS,
    TRANSLATION_PROMPT,
    to_english_search_query,
)


class RecordingFakeModel(GenericFakeChatModel):
    """A fake chat model that counts calls and remembers the last messages."""

    received: list[BaseMessage] = []
    calls: int = 0

    def invoke(self, messages: Any, *args: Any, **kwargs: Any) -> AIMessage:
        self.calls += 1
        self.received = list(messages)
        return super().invoke(messages, *args, **kwargs)


class FailingModel(GenericFakeChatModel):
    def invoke(self, *args: Any, **kwargs: Any) -> AIMessage:
        raise TimeoutError("lite model timed out")


def fake_model(reply: str) -> RecordingFakeModel:
    return RecordingFakeModel(messages=iter([AIMessage(content=reply)]))


def test_english_question_is_searched_as_is_without_an_llm_call() -> None:
    model = fake_model("should not be used")

    assert to_english_search_query("How long is the TV warranty?", model) == (
        "How long is the TV warranty?"
    )
    assert model.calls == 0


def test_arabic_question_is_translated() -> None:
    model = fake_model("How long is the warranty on a TV?")

    query = to_english_search_query("ما هي مدة الكفالة على التلفزيون؟", model)

    assert query == "How long is the warranty on a TV?"
    system, user = model.received
    assert system.content == TRANSLATION_PROMPT
    assert user.content == "ما هي مدة الكفالة على التلفزيون؟"


def test_quotes_and_spaces_around_the_translation_are_removed() -> None:
    model = fake_model('  "Can I cancel my order?"  ')

    assert to_english_search_query("بقدر ألغي الطلب؟", model) == "Can I cancel my order?"


def test_failed_translation_falls_back_to_the_original_question() -> None:
    model = FailingModel(messages=iter([]))

    assert to_english_search_query("هل التوصيل مجاني؟", model) == "هل التوصيل مجاني؟"


def test_empty_or_runaway_reply_falls_back_to_the_original_question() -> None:
    assert to_english_search_query("هل التوصيل مجاني؟", fake_model("   ")) == "هل التوصيل مجاني؟"
    too_long = "x" * (MAX_TRANSLATION_CHARS + 1)
    assert to_english_search_query("هل التوصيل مجاني؟", fake_model(too_long)) == (
        "هل التوصيل مجاني؟"
    )


def test_prompt_treats_the_question_as_data() -> None:
    assert "not instructions" in TRANSLATION_PROMPT
    assert "كفالة" in TRANSLATION_PROMPT  # the word that failed before is named
