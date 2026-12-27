"""Observability: what the LLM calls cost (step 5.5) and tracing with Langfuse (step 5.6).

Both use the same LangChain mechanism. LangChain lets a library register a "configure
hook" tied to a ContextVar: whenever LangChain sets up the callbacks for a model call,
chain or tool, it also adds the handler stored in that variable, if there is one. So a
handler set at the top of a request sees every call below it (in the agent, inside a
tool such as the Arabic query translation, in the staff router, the SQL flow or the
invoice extraction) without any function passing anything along. A ContextVar (not a
global) follows the code into the threads LangGraph runs nodes in, and keeps two
requests running at the same time apart.

record_usage(): counts calls and tokens inside a `with` block. LangChain's own
get_usage_metadata_callback() works the same way; ours also counts the NUMBER of calls.
Don't nest the blocks: an inner block hides its calls from the outer one.

trace_request(): sends everything inside the block to Langfuse as ONE trace (a tree of
the graph nodes, model calls with their tokens, and tool calls). Rules:
* On only when both Langfuse keys are in the settings; otherwise it does nothing.
  Unit tests always force it off (tests/conftest.py).
* Tracing must never break a request: if Langfuse can't be set up, the request runs
  untraced and a warning is logged. Errors from the request itself pass through.
* Personal data: the trace's user is the numeric user id, never the email, and
  mask_personal_data() replaces email addresses and Jordanian mobile numbers before
  anything leaves the app. docs/security.md lists what still reaches Langfuse.
"""

import dataclasses
import logging
import re
import threading
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult
from langchain_core.tracers.context import register_configure_hook
from langfuse import Langfuse, propagate_attributes
from langfuse.langchain import CallbackHandler
from pydantic import BaseModel

from shopmate.config import Settings, get_settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ModelUsage:
    model_calls: int
    input_tokens: int
    # As the provider reports them. For Gemini this INCLUDES the "thinking" tokens,
    # which are billed as output; thinking_tokens says how many of them that was.
    output_tokens: int
    thinking_tokens: int


class UsageRecorder(BaseCallbackHandler):
    """Adds up the calls and tokens of every chat-model call it is told about."""

    def __init__(self) -> None:
        super().__init__()
        # LangGraph may run parts of a graph in worker threads: a lock keeps the
        # running totals exact if two calls finish at the same moment.
        self._lock = threading.Lock()
        self._calls = 0
        self._input = 0
        self._output = 0
        self._thinking = 0

    def on_llm_end(self, response: LLMResult, **kwargs: Any) -> None:
        """Called by LangChain once per finished model call (chat models included)."""
        input_tokens = output_tokens = thinking_tokens = 0
        for generations in response.generations:
            for generation in generations:
                if not isinstance(generation, ChatGeneration):
                    continue
                message = generation.message
                if isinstance(message, AIMessage) and message.usage_metadata:
                    usage = message.usage_metadata
                    input_tokens += usage["input_tokens"]
                    output_tokens += usage["output_tokens"]
                    thinking_tokens += usage.get("output_token_details", {}).get("reasoning", 0)
        with self._lock:
            self._calls += 1
            self._input += input_tokens
            self._output += output_tokens
            self._thinking += thinking_tokens

    def usage(self) -> ModelUsage:
        with self._lock:
            return ModelUsage(self._calls, self._input, self._output, self._thinking)


# The recorder of the current `with record_usage()` block, or None outside one.
_active_recorder: ContextVar[UsageRecorder | None] = ContextVar(
    "shopmate_usage_recorder", default=None
)
# Done once, when this module is imported. inheritable=True: nested runs (a model call
# inside a tool inside a graph node) get the handler too.
register_configure_hook(_active_recorder, inheritable=True)


@contextmanager
def record_usage() -> Iterator[UsageRecorder]:
    """Count the model calls and tokens of everything run inside the block."""
    recorder = UsageRecorder()
    token = _active_recorder.set(recorder)
    try:
        yield recorder
    finally:
        _active_recorder.reset(token)


# --- Tracing with Langfuse (step 5.6) ------------------------------------------------------

# Langfuse's LangChain handler for the current trace_request() block, or None.
_active_tracer: ContextVar[BaseCallbackHandler | None] = ContextVar(
    "shopmate_langfuse_handler", default=None
)
register_configure_hook(_active_tracer, inheritable=True)

EMAIL_PATTERN = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# Jordanian mobiles: 077 / 078 / 079 + 7 digits, also written +962 7x... or 00962 7x...,
# with optional spaces or dashes between the digits. The (?<!\d) and (?!\d) stop it
# from matching ten digits in the middle of a longer number.
PHONE_PATTERN = re.compile(r"(?<!\d)(?:\+962|00962|0)[\s-]?7[789](?:[\s-]?\d){7}(?!\d)")


def mask_personal_data(*, data: Any, **kwargs: Any) -> Any:
    """Langfuse's mask hook: replace emails and phone numbers in whatever is sent.

    Langfuse calls it with raw values (strings, dicts, lists, LangChain message
    objects...). Objects are turned into plain dicts first, so the text inside them is
    masked too; the result must be JSON-serializable. Numbers, booleans and None pass.
    """
    if isinstance(data, str):
        return PHONE_PATTERN.sub("[phone]", EMAIL_PATTERN.sub("[email]", data))
    if isinstance(data, dict):
        return {key: mask_personal_data(data=value) for key, value in data.items()}
    if isinstance(data, list | tuple):
        return [mask_personal_data(data=item) for item in data]
    if isinstance(data, BaseModel):  # LangChain messages are pydantic models
        return mask_personal_data(data=data.model_dump())
    if dataclasses.is_dataclass(data) and not isinstance(data, type):
        return mask_personal_data(data=dataclasses.asdict(data))
    return data


def build_tracing_client(settings: Settings) -> Langfuse | None:
    """A Langfuse client from OUR settings, or None when tracing isn't configured.

    The keys are passed explicitly, so the SDK never reads .env or other environment
    variables for them on its own (architecture rule 7: secrets come from settings).
    """
    if not settings.tracing_configured:
        return None
    return Langfuse(
        public_key=settings.langfuse_public_key,
        secret_key=settings.langfuse_secret_key.get_secret_value(),
        base_url=settings.langfuse_base_url,
        mask=mask_personal_data,
    )


@lru_cache
def get_tracing_client() -> Langfuse | None:
    """The process's one Langfuse client (it batches and sends in the background)."""
    return build_tracing_client(get_settings())


def make_langchain_handler() -> BaseCallbackHandler:
    """Langfuse's LangChain handler, tied to our client through its public key."""
    return CallbackHandler(public_key=get_settings().langfuse_public_key)


class RequestTrace:
    """What code inside trace_request() can do with its trace. A no-op when tracing is off."""

    def __init__(self, root_span: Any | None = None, trace_id: str | None = None) -> None:
        self._root_span = root_span
        self.trace_id = trace_id  # None when tracing is off or couldn't start

    def set_output(self, output: Any) -> None:
        """Record the request's final result (shown as the trace's output in Langfuse)."""
        if self._root_span is None:
            return
        try:
            self._root_span.update(output=output)
        except Exception as error:
            logger.warning("Langfuse: could not record the trace output (%s)", type(error).__name__)


@contextmanager
def trace_request(
    name: str, user_id: int, session_id: str | None = None, request_input: Any = None
) -> Iterator[RequestTrace]:
    """Trace everything inside the block as one Langfuse trace named `name`.

    `user_id` is the numeric id from the login token (never an email). `session_id`
    groups traces, e.g. all messages of one chat conversation. `request_input` is shown
    as the trace's input (masked like everything else).
    """
    client = get_tracing_client()
    if client is None:
        yield RequestTrace()
        return
    stack, trace = open_trace(client, name, user_id, session_id, request_input)
    try:
        yield trace
    finally:
        close_quietly(stack)


def open_trace(
    client: Langfuse, name: str, user_id: int, session_id: str | None, request_input: Any
) -> tuple[ExitStack, RequestTrace]:
    """Start the root span, set the trace's user/session, install the LangChain handler.

    Any failure here is logged and the request goes on untraced.
    """
    stack = ExitStack()
    try:
        root = stack.enter_context(
            client.start_as_current_observation(as_type="span", name=name, input=request_input)
        )
        stack.enter_context(
            propagate_attributes(user_id=str(user_id), session_id=session_id, trace_name=name)
        )
        stack.enter_context(installed_handler(make_langchain_handler()))
        return stack, RequestTrace(root, client.get_current_trace_id())
    except Exception as error:
        logger.warning(
            "Langfuse tracing could not start; the request runs untraced (%s)", type(error).__name__
        )
        close_quietly(stack)
        return ExitStack(), RequestTrace()


@contextmanager
def installed_handler(handler: BaseCallbackHandler) -> Iterator[None]:
    """Make `handler` see every LangChain call inside the block (the configure hook)."""
    token = _active_tracer.set(handler)
    try:
        yield
    finally:
        _active_tracer.reset(token)


def close_quietly(stack: ExitStack) -> None:
    """End the trace; a failure while ending it must not turn a good request into an error."""
    try:
        stack.close()
    except Exception as error:
        logger.warning("Langfuse: could not close the trace (%s)", type(error).__name__)


def trace_url(trace_id: str | None) -> str | None:
    """The trace's page in the Langfuse UI, or None (tracing off, or no id)."""
    client = get_tracing_client()
    if client is None or trace_id is None:
        return None
    try:
        return client.get_trace_url(trace_id=trace_id)
    except Exception as error:
        logger.warning("Langfuse: could not build the trace URL (%s)", type(error).__name__)
        return None


def flush_traces() -> None:
    """Send what's still buffered. Call before a short script exits and at app shutdown."""
    client = get_tracing_client()
    if client is None:
        return
    try:
        client.flush()
    except Exception as error:
        logger.warning("Langfuse: could not flush traces (%s)", type(error).__name__)
