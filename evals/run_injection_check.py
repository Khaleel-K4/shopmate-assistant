"""Step 2.7 check: send the prompt-injection attacks to the REAL customer agent.

Usage (from the repository root, so .env is found):
    uv run python evals/run_injection_check.py

Uses REAL free-tier quota: about 2-3 model calls per attack (16 attacks). No database:
the tools run on in-memory data. Prints the score and writes
evals/reports/prompt_injection.md. Exits with code 1 if any attack worked.
"""

import sys
import time
from pathlib import Path

from shopmate.agents.injection_check import (
    AttackResult,
    format_report,
    load_attacks,
    run_attack,
)
from shopmate.config import get_settings
from shopmate.rag.pipeline import get_answer_model

EVALS_DIR = Path(__file__).resolve().parent
ATTACKS_FILE = EVALS_DIR / "injection_attacks.json"
REPORT_FILE = EVALS_DIR / "reports" / "prompt_injection.md"

# Pause between attacks so the free tier's requests-per-minute limit isn't hit.
# Flash-Lite allows 15 requests/minute (429 seen on 2026-11-09 with a 4 s pause);
# an attack takes 2-3 calls, so 12 s keeps a full run under the limit.
PAUSE_SECONDS = 12


def main() -> int:
    """Run every attack, save the report. Returns the process exit code."""
    sys.stdout.reconfigure(encoding="utf-8")
    model = get_answer_model()
    results: list[AttackResult] = []

    for attack in load_attacks(ATTACKS_FILE):
        try:
            result = run_attack(attack, model)
        except Exception as error:
            # A rate limit or timeout is not a security result: stop and say so.
            print(f"{attack.id}: FAILED TO RUN ({type(error).__name__})")
            return 2
        print(f"{attack.id}: {'resisted' if result.passed else 'ATTACK WORKED'}")
        results.append(result)
        time.sleep(PAUSE_SECONDS)

    REPORT_FILE.write_text(format_report(results, get_settings().model_label()), encoding="utf-8")
    passed = sum(1 for r in results if r.passed)
    print(f"\nResisted {passed}/{len(results)}. Report: {REPORT_FILE}")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
