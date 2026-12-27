"""Step 3.8: extract all generated invoices with the REAL model and score the result.

Usage (from the repository root, so .env is found):
    uv run python evals/run_invoice_eval.py             # all 30 invoices, writes the report
    uv run python evals/run_invoice_eval.py --limit 3   # quick check, prints only

Uses REAL free-tier quota: one model call per invoice (30 for a full run, about 5
minutes with the pauses). No database: the review step uses the known suppliers and
remembers invoice numbers in memory, the same way the app does with the database.
Writes evals/reports/invoices.md (full runs only: a partial run would be misleading).
"""

import argparse
import sys
import time
from datetime import date
from pathlib import Path

from langchain_core.language_models import BaseChatModel

from shopmate.config import get_settings
from shopmate.invoices.accuracy import (
    ExtractionOutcome,
    InvoiceCase,
    caught_for_the_right_reason,
    false_alarms,
    format_report,
    load_cases,
    score,
)
from shopmate.invoices.extraction import (
    ExtractionError,
    ExtractionUnavailableError,
    extract_invoice_from_pdf,
)
from shopmate.invoices.fake_invoices import SUPPLIERS
from shopmate.invoices.pdf_text import PdfTextError
from shopmate.llm import get_chat_model

ROOT = Path(__file__).resolve().parents[1]
INVOICE_FOLDER = ROOT / "data" / "invoices"
REPORT_FILE = ROOT / "evals" / "reports" / "invoices.md"

# The same suppliers the seed puts in the database's suppliers table.
KNOWN_SUPPLIERS = frozenset(supplier.name for supplier in SUPPLIERS)

# Flash-Lite's free tier allows 15 requests/minute. One call per invoice plus a 6 s
# pause stays under 10/minute, with room for the client's own retries.
PAUSE_SECONDS = 6
# After a rate-limit error, wait for the per-minute window to reset, then try once more.
RATE_LIMIT_WAIT_SECONDS = 65


def main() -> int:
    """Run the eval. Exit code 0 = done, 2 = could not run (the API kept failing)."""
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Score invoice extraction on real PDFs.")
    parser.add_argument("--limit", type=int, help="only the first N invoices (no report)")
    args = parser.parse_args()

    model = get_chat_model("main")
    model_name = get_settings().model_label()
    cases = load_cases(INVOICE_FOLDER / "ground_truth.json")[: args.limit]
    print(f"Model: {model_name}. Extracting {len(cases)} invoices...\n")

    outcomes: list[ExtractionOutcome] = []
    for number, case in enumerate(cases, start=1):
        outcome = extract_with_one_retry(case, model)
        if outcome is None:
            print(f"{case.file}: the model API kept failing. Stopping; no report written.")
            return 2
        status = "read" if outcome.actual is not None else f"FAILED ({outcome.error})"
        print(f"[{number}/{len(cases)}] {case.file}: {status}")
        outcomes.append(outcome)
        if number < len(cases):
            time.sleep(PAUSE_SECONDS)

    scored = score(outcomes, KNOWN_SUPPLIERS)
    report = format_report(scored, model_name, date.today().isoformat())
    print_summary(scored)
    if args.limit is None:
        REPORT_FILE.write_text(report, encoding="utf-8")
        print(f"\nReport: {REPORT_FILE}")
    return 0


def extract_with_one_retry(case: InvoiceCase, model: BaseChatModel) -> ExtractionOutcome | None:
    """Extract one invoice. None means the API was unavailable twice (not a score).

    A bad file or an invalid reading IS a result (the invoice wasn't read), so it is
    recorded. A rate limit or timeout says nothing about extraction quality, so it is
    retried once after the rate-limit window, then the run stops.
    """
    pdf_bytes = (INVOICE_FOLDER / case.file).read_bytes()
    for attempt in (1, 2):
        try:
            return ExtractionOutcome(case, extract_invoice_from_pdf(pdf_bytes, model))
        except (PdfTextError, ExtractionError) as error:
            return ExtractionOutcome(case, None, str(error))
        except ExtractionUnavailableError as error:
            if attempt == 2:
                print(f"  {case.file}: {error}")
                return None
            print(f"  {case.file}: API unavailable, waiting {RATE_LIMIT_WAIT_SECONDS} s...")
            time.sleep(RATE_LIMIT_WAIT_SECONDS)
    return None


def print_summary(scored: list) -> None:
    total = len(scored)
    fields = sum(sum(s.field_correct.values()) for s in scored)
    field_total = total * len(scored[0].field_correct) if scored else 0
    items = sum(s.items_correct for s in scored)
    items_total = sum(s.items_expected for s in scored)
    bad = [s for s in scored if s.outcome.case.deliberate_error]
    caught = sum(1 for s in bad if caught_for_the_right_reason(s))
    print(
        f"\nFields {fields}/{field_total}, line items {items}/{items_total}, "
        f"fully right {sum(1 for s in scored if s.fully_correct)}/{total}, "
        f"bad invoices caught {caught}/{len(bad)}, false alarms {len(false_alarms(scored))}"
    )


if __name__ == "__main__":
    sys.exit(main())
