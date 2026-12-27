"""Smoke test: send one real question to the configured LLM and print the reply.

Usage (from the repository root, so .env is found):
    uv run python scripts/smoke_llm.py            # main model (LLM_MODEL)
    uv run python scripts/smoke_llm.py --lite     # cheaper model (LLM_MODEL_LITE)

Uses a tiny amount of free-tier quota per run.
"""

import argparse
import sys
import time

from shopmate.config import get_settings
from shopmate.llm import ask, get_chat_model

QUESTION = "In one short sentence: what is the capital of Jordan?"


def main() -> int:
    """Ask the question, print reply and timing. Returns the process exit code."""
    parser = argparse.ArgumentParser(description="Send one question to the LLM.")
    parser.add_argument("--lite", action="store_true", help="use LLM_MODEL_LITE")
    args = parser.parse_args()

    settings = get_settings()
    kind = "lite" if args.lite else "main"
    model_name = settings.model_label("lite" if args.lite else "main")
    print(
        f"Model: {model_name} (timeout {settings.llm_timeout_seconds:g} s, "
        f"max {settings.llm_max_attempts} attempts)"
    )

    model = get_chat_model(kind)
    started = time.perf_counter()
    try:
        reply = ask(model, QUESTION)
    except Exception as error:
        # A smoke script should explain, not dump a stack trace. Typical causes:
        # timeout (model hung), 429 (free-tier rate limit), 401 (wrong API key).
        elapsed = time.perf_counter() - started
        print(f"FAILED after {elapsed:.1f} s: {type(error).__name__}", file=sys.stderr)
        return 1

    elapsed = time.perf_counter() - started
    print(f"Reply ({elapsed:.1f} s): {reply}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
