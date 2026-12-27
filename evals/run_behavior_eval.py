"""Step 5.4: check the recorded agent runs for the right behaviour.

Usage (from the repository root, after evals/run_golden_agent.py):
    uv run python evals/run_behavior_eval.py

No LLM calls and no database: the checks read evals/runs/agent_runs.jsonl, so the run
takes seconds and gives the same result every time. Writes evals/reports/behavior.md.
The rules live in src/shopmate/agents/behavior_eval.py.
"""

import sys
from pathlib import Path

from shopmate.agents.behavior_eval import check_case, format_report, headline_rates
from shopmate.agents.golden_run import load_runs
from shopmate.agents.golden_set import load_golden_set

EVALS_DIR = Path(__file__).resolve().parent
GOLDEN_SET_FILE = EVALS_DIR / "golden_set.jsonl"
RUNS_FILE = EVALS_DIR / "runs" / "agent_runs.jsonl"
REPORT_FILE = EVALS_DIR / "reports" / "behavior.md"


def main() -> int:
    """Exit code 0 = report written, 1 = some golden cases have no recorded run."""
    sys.stdout.reconfigure(encoding="utf-8")
    cases = load_golden_set(GOLDEN_SET_FILE)
    runs = load_runs(RUNS_FILE)
    missing = [case.id for case in cases if case.id not in runs]
    if missing:
        print(f"No recorded agent run for {missing}. Run evals/run_golden_agent.py first.")
        return 1

    outcomes = [check_case(case, runs[case.id]) for case in cases]
    REPORT_FILE.write_text(format_report(outcomes), encoding="utf-8")

    passed = sum(outcome.passed for outcome in outcomes)
    print(f"Behaving right: {passed}/{len(outcomes)} cases")
    for rate in headline_rates(outcomes):
        print(f"  {rate.label}: {rate.text()}")
    for outcome in outcomes:
        for check in outcome.failed_checks:
            print(f"  FAILED {outcome.case.id}: {check.name}: {check.detail}")
    print(f"Report: {REPORT_FILE.relative_to(EVALS_DIR.parent)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
