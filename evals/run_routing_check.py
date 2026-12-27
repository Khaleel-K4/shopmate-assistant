"""Step 4.6 check: send the labelled staff messages to the REAL routing model.

Usage (from the repository root, so .env is found):
    uv run python evals/run_routing_check.py

Uses REAL free-tier quota: one lite-model call per message (20 messages, ~2 minutes with
the pauses). No database. Prints each choice and writes evals/reports/staff_routing.md.
Exit code: 0 = target met (at least 18/20), 1 = target missed, 2 = couldn't finish.
"""

import sys
import time
from pathlib import Path

from shopmate.agents.routing_check import (
    RoutingResult,
    check_example,
    chosen_label,
    format_report,
    load_examples,
    meets_target,
)
from shopmate.agents.sql_flow import ModelUnavailableError
from shopmate.config import get_settings
from shopmate.llm import get_chat_model

EVALS_DIR = Path(__file__).resolve().parent
EXAMPLES_FILE = EVALS_DIR / "staff_routing_set.json"
REPORT_FILE = EVALS_DIR / "reports" / "staff_routing.md"

# Flash-Lite's free tier allows 15 requests/minute, so at least 4 s between calls.
PAUSE_SECONDS = 5


def main() -> int:
    """Route every message, save the report. Returns the process exit code."""
    sys.stdout.reconfigure(encoding="utf-8")
    model = get_chat_model("lite")
    results: list[RoutingResult] = []

    for example in load_examples(EXAMPLES_FILE):
        try:
            result = check_example(example, model)
        except ModelUnavailableError as error:
            # A rate limit or timeout says nothing about routing: stop, write no report.
            print(f"{example.id}: FAILED TO RUN ({error})")
            return 2
        verdict = "ok" if result.correct else "WRONG"
        print(f"{example.id}: {chosen_label(result.chosen)} ({verdict})")
        results.append(result)
        time.sleep(PAUSE_SECONDS)

    REPORT_FILE.write_text(
        format_report(results, get_settings().model_label("lite")), encoding="utf-8"
    )
    correct = sum(1 for r in results if r.correct)
    print(f"\nRouted correctly: {correct}/{len(results)}. Report: {REPORT_FILE}")
    return 0 if meets_target(results) else 1


if __name__ == "__main__":
    sys.exit(main())
