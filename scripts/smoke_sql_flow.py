"""Smoke test: ask the real "Ask your data" flow one question, as staff would.

Usage (from the repository root, so .env is found):
    uv run python scripts/smoke_sql_flow.py "What was our revenue last month?"
    uv run python scripts/smoke_sql_flow.py "كم طلباً أُلغي في الشهر الماضي؟"

Uses REAL free-tier quota: 1-3 calls to LLM_MODEL (writing SQL) and 1 call to
LLM_MODEL_LITE (the short answer). Needs ANALYTICS_DATABASE_URL in .env.
The SQL runs as the read-only analytics role, never as the admin user.
"""

import argparse
import sys
import time

from shopmate.agents.sql_flow import answer_data_question
from shopmate.analytics.executor import QueryResult, run_read_only
from shopmate.analytics.sql_guard import SafeQuery
from shopmate.db.analytics_role import get_analytics_connection
from shopmate.llm import get_chat_model

ROWS_TO_PRINT = 10


def main() -> int:
    """Run the flow once and print what happened. Returns the process exit code."""
    parser = argparse.ArgumentParser(description="Ask the data one staff question.")
    parser.add_argument("question", help="the staff member's question")
    args = parser.parse_args()

    # Arabic output must not crash a Windows console that isn't set to UTF-8.
    sys.stdout.reconfigure(encoding="utf-8")

    started = time.perf_counter()
    try:
        with get_analytics_connection() as conn:

            def run_query(query: SafeQuery) -> QueryResult:
                return run_read_only(conn, query)

            result = answer_data_question(
                args.question, get_chat_model("main"), get_chat_model("lite"), run_query
            )
    except Exception as error:
        # Typical causes: 429 (free-tier rate limit), timeout, wrong ANALYTICS_DATABASE_URL.
        elapsed = time.perf_counter() - started
        print(f"FAILED after {elapsed:.1f} s: {type(error).__name__}", file=sys.stderr)
        return 1

    elapsed = time.perf_counter() - started
    print(f"Status: {result.status}  (attempts: {result.attempts}, {elapsed:.1f} s)")
    for number, error in enumerate(result.errors, start=1):
        print(f"  attempt {number} failed: {error}")
    print(f"SQL:\n{result.sql}")
    if result.columns:
        print(f"Rows ({len(result.rows)}, first {ROWS_TO_PRINT} shown):")
        print("  " + " | ".join(result.columns))
        for row in result.rows[:ROWS_TO_PRINT]:
            print("  " + " | ".join(str(value) for value in row))
    print(f"Answer:\n{result.answer}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
