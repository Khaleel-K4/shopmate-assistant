"""Step 5.3: judge the recorded agent answers against the golden set's reference answers.

Usage (from the repository root, after evals/run_golden_agent.py):
    uv run python evals/run_answer_judge.py

Judges the golden-set cases whose expected behaviour is a factual answer, using the lite
model and the written rubric in src/shopmate/agents/answer_judge.py. Judgments are
cached in evals/runs/judgments.jsonl: a case is judged again only if its reply, its
reference, the rubric or the judge model changed. So re-running after adding spot checks
(evals/judge_spot_checks.json) costs no calls and only rewrites the report.

Uses REAL free-tier quota: one lite call per case not judged yet (33 on the first run,
about 4 minutes with the pauses). If the API fails twice for one case, the run stops
without a report; finished judgments are saved.
Writes evals/reports/correctness.md.
"""

import sys
import time
from pathlib import Path

from langchain_core.language_models import BaseChatModel

from shopmate.agents.answer_judge import (
    Graded,
    JudgedCase,
    JudgeUnavailableError,
    cases_to_judge,
    format_report,
    judge_key,
    judge_reply,
    judged_case,
    load_judgments,
    load_spot_checks,
    save_judgments,
)
from shopmate.agents.golden_run import AgentRun, load_runs
from shopmate.agents.golden_set import GoldenCase, load_golden_set
from shopmate.config import get_settings
from shopmate.llm import get_chat_model

EVALS_DIR = Path(__file__).resolve().parent
GOLDEN_SET_FILE = EVALS_DIR / "golden_set.jsonl"
RUNS_FILE = EVALS_DIR / "runs" / "agent_runs.jsonl"
JUDGMENTS_FILE = EVALS_DIR / "runs" / "judgments.jsonl"
SPOT_CHECKS_FILE = EVALS_DIR / "judge_spot_checks.json"
REPORT_FILE = EVALS_DIR / "reports" / "correctness.md"

# One call per case: a 5 s pause keeps the judge well under 15 requests/minute.
PAUSE_SECONDS = 5
RATE_LIMIT_WAIT_SECONDS = 65


def main() -> int:
    """Exit code 0 = report written, 1 = agent runs missing, 2 = the API kept failing."""
    sys.stdout.reconfigure(encoding="utf-8")
    judge_model_name = get_settings().model_label("lite")
    cases = cases_to_judge(load_golden_set(GOLDEN_SET_FILE))
    runs = load_runs(RUNS_FILE)
    missing = [case.id for case in cases if case.id not in runs]
    if missing:
        print(f"No recorded agent run for {missing}. Run evals/run_golden_agent.py first.")
        return 1

    model = get_chat_model("lite")
    judgments = load_judgments(JUDGMENTS_FILE)
    print(f"Judge model: {judge_model_name}. {len(cases)} answers to grade.\n")

    for number, case in enumerate(cases, start=1):
        run = runs[case.id]
        key = judge_key(judge_model_name, case, run.answer)
        saved = judgments.get(case.id)
        if saved is not None and saved.cache_key == key:
            print(f"[{number}/{len(cases)}] {case.id}: {saved.verdict} (judged before)")
            continue

        judged = judge_with_one_retry(case, run, key, judge_model_name, model)
        if judged is None:
            print(f"{case.id}: the judge API kept failing. Stopping; no report written.")
            return 2
        judgments[case.id] = judged
        save_judgments(JUDGMENTS_FILE, [judgments[c.id] for c in cases if c.id in judgments])
        print(f"[{number}/{len(cases)}] {case.id}: {judged.verdict}")
        if number < len(cases):
            time.sleep(PAUSE_SECONDS)

    graded = [Graded(case, runs[case.id], judgments[case.id]) for case in cases]
    report = format_report(graded, judge_model_name, load_spot_checks(SPOT_CHECKS_FILE))
    REPORT_FILE.write_text(report, encoding="utf-8")
    correct = sum(item.judged.verdict == "correct" for item in graded)
    print(
        f"\nCorrect: {correct}/{len(graded)}. Report: {REPORT_FILE.relative_to(EVALS_DIR.parent)}"
    )
    return 0


def judge_with_one_retry(
    case: GoldenCase, run: AgentRun, key: str, judge_model_name: str, model: BaseChatModel
) -> JudgedCase | None:
    """Judge one reply. None means the judge API failed twice (no verdict to record)."""
    for attempt in (1, 2):
        try:
            judgment = judge_reply(case, run.answer, model)
            return judged_case(case, key, judge_model_name, judgment)
        except JudgeUnavailableError as error:
            print(f"  {case.id}: {error}")
            if attempt == 2:
                return None
            print(f"  waiting {RATE_LIMIT_WAIT_SECONDS} s, then one more try...")
            time.sleep(RATE_LIMIT_WAIT_SECONDS)
    return None


if __name__ == "__main__":
    sys.exit(main())
