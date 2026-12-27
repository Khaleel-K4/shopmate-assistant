"""Phase 5: run the REAL customer agent on all 50 golden-set cases and record the replies.

Usage (from the repository root, after migrate + seed + ingest_policies):
    uv run python evals/run_golden_agent.py             # runs every case not recorded yet
    uv run python evals/run_golden_agent.py --limit 3   # only the first 3 cases
    uv run python evals/run_golden_agent.py --rerun     # new answers even for recorded cases
    uv run python evals/run_golden_agent.py --runs-file evals/runs/perf_chat_runs.jsonl

Writes evals/runs/agent_runs.jsonl (used by 5.3 and 5.4), or the file given with
--runs-file: step 5.5 records a second, separate run there, so the replies behind 5.3's
spot check stay exactly as they were. Each run also counts model calls and tokens (from
step 5.5 on; older records have none). Uses REAL free-tier quota:
2-3 model calls per case plus a lite call for an Arabic policy search, with a 12 s pause
between cases (Flash-Lite allows 15 requests/minute): about 15 minutes for all 50.
Tickets are recorded, never written to the database (see agents/golden_run.py).

If the model API fails twice in a row for one case, the run stops. Every finished case is
already saved, so running the command again continues where it stopped.
"""

import argparse
import sys
import time
from pathlib import Path

from langchain_core.language_models import BaseChatModel

from shopmate.agents.golden_run import AgentRun, load_runs, run_case, run_key, save_runs
from shopmate.agents.golden_set import GoldenCase, load_golden_set
from shopmate.config import get_settings
from shopmate.db.connection import get_connection
from shopmate.db.users import get_user_by_email
from shopmate.llm import get_chat_model
from shopmate.rag.embeddings import get_embeddings
from shopmate.tools.customer_tools import ToolBackend, real_backend

EVALS_DIR = Path(__file__).resolve().parent
GOLDEN_SET_FILE = EVALS_DIR / "golden_set.jsonl"
RUNS_FILE = EVALS_DIR / "runs" / "agent_runs.jsonl"

# Flash-Lite's free tier allows 15 requests/minute and one case makes up to ~4 calls.
PAUSE_SECONDS = 12
# After an API failure, wait for the per-minute window to reset, then try once more.
RATE_LIMIT_WAIT_SECONDS = 65


def main() -> int:
    """Exit code 0 = every selected case recorded, 1 = setup problem, 2 = the API kept failing."""
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Record the real agent's golden-set replies.")
    parser.add_argument("--limit", type=int, help="only the first N cases")
    parser.add_argument("--rerun", action="store_true", help="ignore recorded replies")
    parser.add_argument(
        "--runs-file", type=Path, default=RUNS_FILE, help=f"where to record (default {RUNS_FILE})"
    )
    args = parser.parse_args()
    runs_file: Path = args.runs_file.resolve()

    model_name = get_settings().model_label()
    model = get_chat_model("main")
    all_cases = load_golden_set(GOLDEN_SET_FILE)
    customer_ids = look_up_customer_ids(all_cases)
    if customer_ids is None:
        return 1

    runs = load_runs(runs_file)
    backend = real_backend()
    # Load the local embedding model now. Otherwise the first case's time would include
    # loading it (~10 s), and 5.5's latency numbers would be skewed by one slow case.
    get_embeddings().embed_query("warm-up")
    selected = all_cases[: args.limit]
    print(f"Agent model: {model_name}. {len(selected)} cases, {len(runs)} recorded before.\n")

    for number, case in enumerate(selected, start=1):
        saved = runs.get(case.id)
        if not args.rerun and saved is not None and saved.cache_key == run_key(case, model_name):
            print(f"[{number}/{len(selected)}] {case.id}: recorded before, skipped")
            continue

        run = run_with_one_retry(case, customer_ids[case.customer], model, model_name, backend)
        if run is None:
            print(f"{case.id}: the model API kept failing. Stopping; finished cases are saved.")
            return 2
        runs[case.id] = run
        save_runs(runs_file, [runs[c.id] for c in all_cases if c.id in runs])
        status = "answered" if run.answered else "NOT answered"
        tools = ", ".join(call.tool for call in run.tool_calls) or "no tools"
        calls = f", {run.usage.model_calls} model calls" if run.usage else ""
        print(
            f"[{number}/{len(selected)}] {case.id}: {status}, {tools}, {run.seconds:.1f} s{calls}"
        )
        if number < len(selected):
            time.sleep(PAUSE_SECONDS)

    print(f"\nSaved {len(runs)} runs to {runs_file}")
    return 0


def look_up_customer_ids(cases: list[GoldenCase]) -> dict[str, int] | None:
    """customer_id of each demo login, as a login token would carry it."""
    ids = {}
    with get_connection() as conn:
        for email in sorted({case.customer for case in cases}):
            user = get_user_by_email(conn, email)
            if user is None or user.customer_id is None:
                print(f"{email} is not a customer login. Run scripts/seed.py.", file=sys.stderr)
                return None
            ids[email] = user.customer_id
    return ids


def run_with_one_retry(
    case: GoldenCase,
    customer_id: int,
    model: BaseChatModel,
    model_name: str,
    backend: ToolBackend,
) -> AgentRun | None:
    """Run one case. None means it failed twice (an API problem, not an answer to score)."""
    for attempt in (1, 2):
        try:
            return run_case(case, customer_id, model, model_name, backend)
        except Exception as error:
            print(f"  {case.id}: {type(error).__name__}")
            if attempt == 2:
                return None
            print(f"  waiting {RATE_LIMIT_WAIT_SECONDS} s, then one more try...")
            time.sleep(RATE_LIMIT_WAIT_SECONDS)
    return None


if __name__ == "__main__":
    sys.exit(main())
