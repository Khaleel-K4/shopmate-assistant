"""The one place where chat models are created (architecture rule 4).

Every other module asks for a model with `get_chat_model()` and only uses LangChain's
provider-neutral interface (`invoke`, `bind_tools`, `with_structured_output`). Moving
from Gemini to e.g. Azure OpenAI is then a config change plus one branch below; no
other file imports a provider package.

Timeout and retry (architecture rule 5) are set on the provider's client here, not
wrapped around the model with LangChain's `.with_retry()`. That wrapper returns an
object without `bind_tools()` / `with_structured_output()`, which the agents
(Phase 2) and the invoice extraction (Phase 4) need.

What the Gemini client does with these settings (checked in the installed source of
langchain-google-genai 4.4 and google-genai 2.34):
* `timeout`: seconds to wait for each HTTP request, then it raises instead of hanging.
* `max_retries`: despite the name, the TOTAL number of attempts including the first.
  Retries happen only for errors worth retrying: 408, 429 (rate limit), 5xx, timeouts
  and connection errors. A wrong API key (401) or a bad request (400) fails at once.
* Waits between attempts grow exponentially with random jitter: about 1 s, 2 s, 4 s,
  capped at 60 s. Jitter stops many clients from retrying at the same moment.
* Worst case for one call: LLM_MAX_ATTEMPTS x LLM_TIMEOUT_SECONDS plus the waits
  (3 x 30 s + ~3 s with the defaults).
* Known limit: on a 429 the SDK ignores the server's suggested wait time. On the free
  tier a per-minute limit can outlast our backoff; the call then fails with a clear
  rate-limit error instead of waiting forever.
"""

from dataclasses import dataclass
from typing import Any, Literal

from groq import APIError
from langchain_core.exceptions import OutputParserException
from langchain_core.language_models import BaseChatModel
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_groq import ChatGroq
from pydantic import ValidationError

from shopmate.config import Settings, get_settings

# "main" = the stronger model (chat, agents, extraction).
# "lite" = the cheaper, faster model (routing, LLM-as-judge).
ModelKind = Literal["main", "lite"]


@dataclass(frozen=True)
class FailoverChat:
    """Bind each provider independently. Retry only the failed inference, never a tool."""

    primary: ChatGroq
    backup: ChatGoogleGenerativeAI

    @staticmethod
    def _pair(primary, backup):
        return primary.with_fallbacks(
            [backup], exceptions_to_handle=(APIError, OutputParserException, ValidationError)
        )

    def invoke(self, messages):
        return self._pair(self.primary, self.backup).invoke(messages)

    def bind_tools(self, tools):
        return self._pair(self.primary.bind_tools(tools), self.backup.bind_tools(tools))

    def with_structured_output(self, schema):
        return self._pair(
            self.primary.with_structured_output(schema, method="json_schema", strict=True),
            self.backup.with_structured_output(schema),
        )


def get_chat_model(
    kind: ModelKind = "main",
    temperature: float | None = None,
    settings: Settings | None = None,
) -> BaseChatModel | FailoverChat:
    """Return a ready-to-use chat model with timeout and retry already configured.

    temperature=None keeps the provider's default. For Gemini 3 models Google advises
    against lowering it: low temperatures can make the model loop or reason worse.
    `settings` is only passed by tests; the app uses the settings from .env.
    """
    settings = settings or get_settings()
    model_name = settings.llm_model if kind == "main" else settings.llm_model_lite

    if settings.llm_provider == "gemini":
        return make_gemini_model(model_name, temperature, settings)
    if settings.llm_provider == "groq":
        backup = make_gemini_model(settings.gemini_fallback_model, temperature, settings)
        if not settings.groq_api_key.get_secret_value().strip():
            return backup
        if model_name != "openai/gpt-oss-120b":
            raise ValueError("Set LLM_MODEL and LLM_MODEL_LITE to openai/gpt-oss-120b for Groq")
        primary = ChatGroq(
            model=model_name,
            api_key=settings.groq_api_key,
            timeout=settings.llm_timeout_seconds,
            max_retries=0,
            model_kwargs={"include_reasoning": False},
            **({"temperature": temperature} if temperature is not None else {}),
        )
        return FailoverChat(primary, backup)
    raise ValueError(f"No chat model factory for LLM provider {settings.llm_provider!r}")


def make_gemini_model(
    model_name: str, temperature: float | None, settings: Settings
) -> ChatGoogleGenerativeAI:
    """Build a Gemini chat model from the settings."""
    options: dict[str, Any] = {}
    if temperature is not None:
        # Only passed when asked for, so the library can apply Gemini's own default.
        options["temperature"] = temperature

    return ChatGoogleGenerativeAI(
        model=model_name,
        # Passed as SecretStr, so the key stays hidden if the model object is printed.
        google_api_key=settings.gemini_api_key,
        timeout=settings.llm_timeout_seconds,
        max_retries=settings.llm_max_attempts,
        **options,
    )


def ask(model: BaseChatModel, question: str) -> str:
    """Send one question and return the reply as plain text.

    Newer Gemini models return the reply as a list of parts (text plus metadata such
    as "thought signatures") instead of one string. `.text` joins the text parts and
    also works for plain-string replies, so callers always get a str.
    """
    reply = model.invoke(question)
    return reply.text
