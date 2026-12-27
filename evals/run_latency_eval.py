"""Step 5.5: latency p50/p95 and token usage per request type.

Usage (from the repository root):
    uv run python evals/run_golden_agent.py --runs-file evals/runs/perf_chat_runs.jsonl
    uv run python evals/run_latency_eval.py             # staff requests not measured yet + report
    uv run python evals/run_latency_eval.py --rerun     # measure the staff requests again

The first command records the customer chat (50 golden cases, ~130 lite calls, ~15 min).
This script then measures the staff side and writes evals/reports/latency.md:
* Ask your data: the data questions of evals/staff_routing_set.json, through
  answer_with_router, the function behind /staff/ask (needs ANALYTICS_* in .env).
  About 4 calls each, 12 s pause between questions.
* Invoice extraction: invoices 01-10 (all three layouts), PDF text + extraction with the
  main model, nothing saved. One call each, 6 s pause.
Staff samples are cached in evals/runs/perf_staff_runs.jsonl: with nothing new to
measure, the script makes no calls and only rewrites the report. If the API fails twice
for one request, it stops without a report; finished samples are saved.
"""

import argparse
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from shopmate.agents.golden_run import load_runs
from shopmate.agents.golden_set import load_golden_set
from shopmate.agents.latency_eval import (
    ASK_YOUR_DATA,
    INVOICE_EXTRACTION,
    PerfSample,
    chat_samples,
    format_report,
    load_samples,
    measure,
    sample_key,
    save_samples,
)
from shopmate.agents.routing_check import load_examples
from shopmate.agents.sql_flow import ModelUnavailableError
from shopmate.api.staff_ask import answer_with_router
from shopmate.config import get_settings
from shopmate.invoices.extraction import (
    ExtractionError,
    ExtractionUnavailableError,
    extract_invoice_from_pdf,
)
from shopmate.invoices.pdf_text import PdfTextError
from shopmate.llm import get_chat_model

ROOT = Path(__file__).resolve().parents[1]
EVALS_DIR = ROOT / "evals"
GOLDEN_SET_FILE = EVALS_DIR / "golden_set.jsonl"
FIRST_CHAT_RUNS_FILE = EVALS_DIR / "runs" / "agent_runs.jsonl"
PERF_CHAT_RUNS_FILE = EVALS_DIR / "runs" / "perf_chat_runs.jsonl"
PERF_STAFF_FILE = EVALS_DIR / "runs" / "perf_staff_runs.jsonl"
ROUTING_SET_FILE = EVALS_DIR / "staff_routing_set.json"
INVOICE_FOLDER = ROOT / "data" / "invoices"
REPORT_FILE = EVALS_DIR / "reports" / "latency.md"

INVOICE_COUNT = 10
ASK_PAUSE_SECONDS = 12  # ~4 calls per question; Flash-Lite allows 15 requests/minute
INVOICE_PAUSE_SECONDS = 6  # 1 call per invoice
RATE_LIMIT_WAIT_SECONDS = 65
# Errors that mean "the model API was unreachable": retried, never recorded as a sample.
UNAVAILABLE_ERRORS = (ModelUnavailableError, ExtractionUnavailableError)
WHERE = "from the owner's laptop over a home internet connection, to the Gemini API and Supabase"


def main() -> int:
    """Exit code 0 = report written, 1 = chat run missing, 2 = the API kept failing."""
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Latency and tokens per request type.")
    parser.add_argument("--rerun", action="store_true", help="measure staff requests again")
    args = parser.parse_args()

    cases = load_golden_set(GOLDEN_SET_FILE)
    perf_runs = load_runs(PERF_CHAT_RUNS_FILE)
    missing = [c.id for c in cases if c.id not in perf_runs or perf_runs[c.id].usage is None]
    if missing:
        print(f"No chat run with token counts for {len(missing)} cases. First run:")
        print(f"  uv run python evals/run_golden_agent.py --runs-file {PERF_CHAT_RUNS_FILE}")
        return 1

    staff = measure_staff_requests(load_samples(PERF_STAFF_FILE), args.rerun)
    if staff is None:
        return 2

    first_runs = load_runs(FIRST_CHAT_RUNS_FILE)
    first_chat_run = [first_runs[c.id] for c in cases if c.id in first_runs]
    samples = chat_samples(cases, perf_runs) + staff
    REPORT_FILE.write_text(format_report(samples, first_chat_run, WHERE), encoding="utf-8")
    print(f"\nReport: {REPORT_FILE.relative_to(ROOT)}")
    return 0


def measure_staff_requests(saved: dict[str, PerfSample], rerun: bool) -> list[PerfSample] | None:
    """Measure every staff request that isn't saved yet. None = the API kept failing."""
    settings = get_settings()
    ask_models = f"router/summary {settings.model_label('lite')}, SQL {settings.model_label()}"
    invoice_models = f"extraction {settings.model_label()}"
    requests = ask_requests(ask_models) + invoice_requests(invoice_models)

    for number, request in enumerate(requests, start=1):
        label = f"[{number}/{len(requests)}] {request.request_type} {request.item_id}"
        old = saved.get(request.key)
        if not rerun and old is not None and old.models == request.models:
            print(f"{label}: measured before, skipped")
            continue
        sample = measure_with_one_retry(request)
        if sample is None:
            print(f"{label}: the model API kept failing. Stopping; no report written.")
            return None
        saved[request.key] = sample
        save_samples(PERF_STAFF_FILE, list(saved.values()))
        print(
            f"{label}: {sample.seconds:.1f} s, {sample.usage.model_calls} calls, {sample.outcome}"
        )
        if number < len(requests):
            time.sleep(request.pause_seconds)

    return [saved[request.key] for request in requests]


@dataclass(frozen=True)
class StaffRequest:
    request_type: str
    item_id: str
    models: str
    action: Callable[[], str]  # does the request, returns a short outcome text
    pause_seconds: int  # pause after it, for the free tier's per-minute limit

    @property
    def key(self) -> str:
        return sample_key(self.request_type, self.item_id)


def ask_requests(models: str) -> list[StaffRequest]:
    """The routing set's data questions, answered exactly like /staff/ask does."""
    examples = [e for e in load_examples(ROUTING_SET_FILE) if e.expected == "data_question"]
    return [
        StaffRequest(
            ASK_YOUR_DATA, example.id, models, ask_action(example.message), ASK_PAUSE_SECONDS
        )
        for example in examples
    ]


def ask_action(question: str) -> Callable[[], str]:
    def action() -> str:
        reply = answer_with_router(question)
        status = reply.data.status if reply.data is not None else "no data"
        return f"{reply.route}/{status}"

    return action


def invoice_requests(models: str) -> list[StaffRequest]:
    """Invoices 01-10: the slow part of an upload (PDF text + extraction), nothing saved."""
    files = sorted(INVOICE_FOLDER.glob("invoice_*.pdf"))[:INVOICE_COUNT]
    return [
        StaffRequest(
            INVOICE_EXTRACTION, path.name, models, invoice_action(path), INVOICE_PAUSE_SECONDS
        )
        for path in files
    ]


def invoice_action(path: Path) -> Callable[[], str]:
    def action() -> str:
        pdf_bytes = path.read_bytes()
        try:
            extract_invoice_from_pdf(pdf_bytes, get_chat_model("main"))
        except (PdfTextError, ExtractionError) as error:
            return type(error).__name__  # a result (the invoice wasn't read), still timed
        return "read"

    return action


def measure_with_one_retry(request: StaffRequest) -> PerfSample | None:
    """Measure one request. An unreachable API is retried once after 65 s, then None."""
    for attempt in (1, 2):
        try:
            return measure(request.request_type, request.item_id, request.models, request.action)
        except UNAVAILABLE_ERRORS as error:
            print(f"  {request.item_id}: {type(error).__name__}")
            if attempt == 2:
                return None
            print(f"  waiting {RATE_LIMIT_WAIT_SECONDS} s, then one more try...")
            time.sleep(RATE_LIMIT_WAIT_SECONDS)
    return None


if __name__ == "__main__":
    sys.exit(main())
