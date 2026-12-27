"""Live tests against the real Gemini API.

Opt-in only, because they use free-tier quota: uv run pytest -m llm
"""

import time

import pytest

from shopmate.config import get_settings
from shopmate.llm import ask, get_chat_model

pytestmark = pytest.mark.llm


def test_real_model_answers() -> None:
    reply = ask(get_chat_model("lite"), "In one word: what is the capital of Jordan?")

    assert "amman" in reply.lower()


def test_a_request_that_takes_too_long_fails_instead_of_hanging() -> None:
    """Stands in for the 150 s hang seen in step 0.3.

    A 1 ms timeout is impossible to meet, so the request must give up almost at once.
    (In practice it fails while connecting: httpx raises ConnectTimeout("timed out").
    The same timeout value also limits waiting for the reply, which is what hung in 0.3.)
    model_copy skips validation on purpose: the real config refuses timeouts under 1 s.
    """
    settings = get_settings().model_copy(
        update={"llm_timeout_seconds": 0.001, "llm_max_attempts": 1}
    )
    model = get_chat_model("lite", settings=settings)

    started = time.perf_counter()
    with pytest.raises(Exception, match="timed out"):
        ask(model, "Say hello.")
    elapsed = time.perf_counter() - started

    assert elapsed < 10, f"took {elapsed:.1f} s: the timeout isn't being applied"
