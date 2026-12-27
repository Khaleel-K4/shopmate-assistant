"""Unit tests for the chat model factory. No network: building a model object doesn't
call the API, and replies come from LangChain's fake chat model.
"""

from unittest.mock import patch

import httpx
import pytest
from groq import RateLimitError
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from pydantic import SecretStr

from shopmate.config import Settings
from shopmate.llm import ask, get_chat_model


@pytest.mark.parametrize("mode", ["plain", "tools", "structured"])
def test_groq_rate_limit_retries_only_inference(settings, mode):
    from shopmate.agents.staff_router import RouteDecision

    settings.llm_provider = "groq"
    settings.llm_model = settings.llm_model_lite = "openai/gpt-oss-120b"
    settings.groq_api_key = SecretStr("fake-groq-key")
    model = get_chat_model(settings=settings)
    assert model.primary.max_retries == 0
    assert "fake-groq-key" not in repr(model)

    def check_order(order_id: int) -> str:
        """Check an order."""
        raise AssertionError("Inference must never execute the tool")

    error = RateLimitError(
        "simulated",
        response=httpx.Response(429, request=httpx.Request("POST", "https://example.org")),
        body=None,
    )
    with (
        patch.object(model.primary.client, "create", side_effect=error) as primary,
        patch.object(type(model.backup), "invoke") as backup,
    ):
        backup.return_value = AIMessage(content='{"route":"data_question"}')
        if mode == "tools":
            model = model.bind_tools([check_order])
        if mode == "structured":
            model = model.with_structured_output(RouteDecision)
        reply = model.invoke("Show sales")
        primary.assert_called_once()
        backup.assert_called_once()
        if mode == "structured":
            assert reply.route == "data_question"
        else:
            assert reply == backup.return_value


def test_report_labels_follow_model_configuration(settings):
    assert settings.model_label("lite") == settings.llm_model_lite
    assert settings.model_label() == settings.llm_model
    settings.llm_provider = "groq"
    settings.llm_model = "openai/gpt-oss-120b"
    settings.groq_api_key = SecretStr("fake-groq-key")
    assert settings.model_label() == "openai/gpt-oss-120b (fallback gemini-3.5-flash-lite)"
    settings.groq_api_key = SecretStr("")
    assert settings.model_label() == settings.gemini_fallback_model


def test_missing_groq_key_uses_gemini(settings):
    settings.llm_provider = "groq"
    settings.groq_api_key = SecretStr("")
    assert get_chat_model(settings=settings).model == settings.gemini_fallback_model


@pytest.fixture
def settings() -> Settings:
    """Settings built in code, so the real .env (with the real API key) is never read."""
    return Settings(
        _env_file=None,
        gemini_api_key="test-key-not-real",
        database_url="postgresql://u:p@localhost:5432/db",
        jwt_secret_key="test-jwt-key-" + "x" * 32,
        llm_model="gemini-3.6-flash",
        llm_model_lite="gemini-3.5-flash-lite",
        llm_timeout_seconds=12,
        llm_max_attempts=2,
    )


def test_main_and_lite_use_their_configured_model_names(settings: Settings) -> None:
    assert get_chat_model("main", settings=settings).model == "gemini-3.6-flash"
    assert get_chat_model("lite", settings=settings).model == "gemini-3.5-flash-lite"


def test_timeout_and_attempts_come_from_settings(settings: Settings) -> None:
    model = get_chat_model(settings=settings)

    assert model.timeout == 12
    # The library calls it max_retries, but passes it on as total attempts.
    assert model.max_retries == 2


def test_temperature_is_left_to_gemini_unless_asked_for(settings: Settings) -> None:
    # None = not sent, so the API's own default applies (Google's advice for Gemini 3).
    assert get_chat_model(settings=settings).temperature is None
    assert get_chat_model(temperature=0.2, settings=settings).temperature == 0.2


def test_api_key_is_hidden_when_the_model_is_printed(settings: Settings) -> None:
    model = get_chat_model(settings=settings)

    assert "test-key-not-real" not in repr(model) + str(model)


def test_ask_returns_plain_text_for_a_string_reply() -> None:
    model = GenericFakeChatModel(messages=iter([AIMessage(content="Amman.")]))

    assert ask(model, "Capital of Jordan?") == "Amman."


def test_ask_returns_plain_text_for_a_reply_made_of_parts() -> None:
    """Gemini 3 replies are a list of parts; only the text parts belong in the answer."""
    reply = AIMessage(
        content=[
            {"type": "text", "text": "The capital of Jordan "},
            {"type": "text", "text": "is Amman."},
        ]
    )
    model = GenericFakeChatModel(messages=iter([reply]))

    assert ask(model, "Capital of Jordan?") == "The capital of Jordan is Amman."
