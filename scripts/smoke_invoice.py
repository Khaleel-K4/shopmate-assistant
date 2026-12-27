"""Smoke test: extract a few generated invoices with the real LLM and compare with
the ground truth, field by field.

Usage (from the repository root, so .env is found):
    uv run python scripts/smoke_invoice.py                     # invoices 01-03 (one per layout)
    uv run python scripts/smoke_invoice.py invoice_09.pdf      # any files from data/invoices/
    uv run python scripts/smoke_invoice.py --lite              # use LLM_MODEL_LITE

One model call per invoice. The full accuracy eval over all 30 invoices is step 3.8.
"""

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

from shopmate.config import get_settings
from shopmate.invoices.arithmetic import arithmetic_problems
from shopmate.invoices.extraction import (
    ExtractionError,
    ExtractionUnavailableError,
    extract_invoice_from_pdf,
)
from shopmate.invoices.pdf_text import PdfTextError
from shopmate.invoices.schemas import Invoice
from shopmate.llm import get_chat_model

INVOICE_FOLDER = Path(__file__).resolve().parents[1] / "data" / "invoices"
DEFAULT_FILES = ["invoice_01.pdf", "invoice_02.pdf", "invoice_03.pdf"]
HEADER_FIELDS = [
    "supplier_name",
    "invoice_number",
    "invoice_date",
    "currency",
    "subtotal",
    "tax",
    "total",
]


def main() -> int:
    """Extract each file, print a comparison. Exit code 1 if anything differs."""
    parser = argparse.ArgumentParser(description="Extract invoices with the real LLM.")
    parser.add_argument("files", nargs="*", default=DEFAULT_FILES, help="file names to extract")
    parser.add_argument("--lite", action="store_true", help="use LLM_MODEL_LITE")
    args = parser.parse_args()

    settings = get_settings()
    model_name = settings.model_label("lite" if args.lite else "main")
    model = get_chat_model("lite" if args.lite else "main")
    expected_by_file = load_ground_truth()
    print(f"Model: {model_name}\n")

    all_match = True
    for file_name in args.files:
        all_match &= check_one(file_name, model, expected_by_file[file_name])
    print("All fields match." if all_match else "Some fields differ (see above).")
    return 0 if all_match else 1


def load_ground_truth() -> dict[str, dict[str, Any]]:
    data = json.loads((INVOICE_FOLDER / "ground_truth.json").read_text(encoding="utf-8"))
    return {entry["file"]: entry for entry in data["invoices"]}


def check_one(file_name: str, model: Any, entry: dict[str, Any]) -> bool:
    """Extract one invoice and print each field as OK or DIFF. True if all match."""
    print(f"== {file_name} ({entry['layout']} layout) ==")
    expected = Invoice.model_validate(entry["invoice"])
    started = time.perf_counter()
    try:
        actual = extract_invoice_from_pdf((INVOICE_FOLDER / file_name).read_bytes(), model)
    except (PdfTextError, ExtractionError, ExtractionUnavailableError) as error:
        print(f"  FAILED: {error}\n")
        return False
    print(f"  ({time.perf_counter() - started:.1f} s)")

    all_match = True
    for field in HEADER_FIELDS:
        want, got = getattr(expected, field), getattr(actual, field)
        all_match &= print_comparison(field, want, got)

    all_match &= print_comparison(
        "line item count", len(expected.line_items), len(actual.line_items)
    )
    for number, (want, got) in enumerate(
        zip(expected.line_items, actual.line_items, strict=False), start=1
    ):
        all_match &= print_comparison(f"line {number}", want, got)

    problems = arithmetic_problems(actual)
    print(f"  arithmetic: {problems or 'adds up'}")
    if entry["deliberate_error"]:
        print(f"  (this invoice has a deliberate error: {entry['deliberate_error']})")
    print()
    return all_match


def print_comparison(label: str, expected: Any, actual: Any) -> bool:
    if expected == actual:
        print(f"  OK    {label}: {actual}")
        return True
    print(f"  DIFF  {label}: expected {expected}, got {actual}")
    return False


if __name__ == "__main__":
    sys.exit(main())
