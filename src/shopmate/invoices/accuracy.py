"""Measure invoice extraction against the ground truth (step 3.8).

Pure logic: no LLM, no files written. evals/run_invoice_eval.py does the real
extraction and calls this to score it and write the report.

What is measured, and why:
* Field accuracy: for each header field (supplier, number, date, currency, subtotal,
  tax, total), how many of the 30 invoices got exactly the right value. Exact match on
  exact types: a total off by one fils is wrong.
* Line-item match rate: printed rows extracted exactly right (all four values), by
  position, out of all printed rows. A missed or extra row also shifts nothing else
  into "correct" by accident, because comparison is row by row.
* Invoices fully right: every field and every row exact.
* Bad invoices caught: the 3 deliberate errors must end up `needs_review` FOR THE RIGHT
  REASON (wrong total -> arithmetic, duplicate -> duplicate_number). Being flagged for
  something else doesn't count.
* False alarms: correct invoices flagged `needs_review` anyway (staff time wasted).

A failed extraction counts as every field and every row wrong: from the user's side,
nothing was read.
"""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from shopmate.invoices.review import ReviewContext, invoice_key, review_invoice
from shopmate.invoices.schemas import Invoice

HEADER_FIELDS = (
    "supplier_name",
    "invoice_number",
    "invoice_date",
    "currency",
    "subtotal",
    "tax",
    "total",
)

# Which review reason must flag each kind of deliberate error.
EXPECTED_REASON = {
    "wrong_total": "arithmetic",
    "wrong_line_math": "arithmetic",
    "duplicate_number": "duplicate_number",
}

MAX_MISMATCHES_IN_REPORT = 40


@dataclass(frozen=True)
class InvoiceCase:
    """One ground-truth entry: a file and what is printed on it."""

    file: str
    layout: str
    deliberate_error: str | None
    expected: Invoice


@dataclass(frozen=True)
class ExtractionOutcome:
    """What the extractor returned for one case: an Invoice, or why it failed."""

    case: InvoiceCase
    actual: Invoice | None
    error: str | None = None


@dataclass(frozen=True)
class ScoredInvoice:
    outcome: ExtractionOutcome
    field_correct: dict[str, bool]
    items_correct: int
    items_expected: int
    review_codes: tuple[str, ...]  # reason codes from reviewing the EXTRACTED invoice

    @property
    def fully_correct(self) -> bool:
        return all(self.field_correct.values()) and self.items_correct == self.items_expected

    @property
    def flagged(self) -> bool:
        return bool(self.review_codes)


def load_cases(ground_truth_file: Path) -> list[InvoiceCase]:
    data = json.loads(ground_truth_file.read_text(encoding="utf-8"))
    return [
        InvoiceCase(
            file=entry["file"],
            layout=entry["layout"],
            deliberate_error=entry["deliberate_error"],
            expected=Invoice.model_validate(entry["invoice"]),
        )
        for entry in data["invoices"]
    ]


def field_matches(expected: Invoice, actual: Invoice | None) -> dict[str, bool]:
    """Exact match per header field; everything is wrong if extraction failed."""
    return {
        field: actual is not None and getattr(expected, field) == getattr(actual, field)
        for field in HEADER_FIELDS
    }


def matching_line_items(expected: Invoice, actual: Invoice | None) -> int:
    """How many printed rows were extracted exactly, compared position by position."""
    if actual is None:
        return 0
    return sum(
        1 for want, got in zip(expected.line_items, actual.line_items, strict=False) if want == got
    )


def review_in_order(
    outcomes: Sequence[ExtractionOutcome], known_suppliers: frozenset[str]
) -> list[tuple[str, ...]]:
    """Review each EXTRACTED invoice in file order, as the app would on upload.

    Each saved invoice's key is remembered, so a later invoice with the same supplier
    and number is a duplicate, exactly like in the database. Failed extractions are
    not saved, so they get no reasons and add no key.
    """
    saved_keys: set[tuple[str, str]] = set()
    codes: list[tuple[str, ...]] = []
    for outcome in outcomes:
        invoice = outcome.actual
        if invoice is None:
            codes.append(())
            continue
        context = ReviewContext(known_suppliers, frozenset(saved_keys))
        result = review_invoice(invoice, context)
        codes.append(tuple(reason.code for reason in result.reasons))
        if invoice.supplier_name is not None and invoice.invoice_number is not None:
            saved_keys.add(invoice_key(invoice.supplier_name, invoice.invoice_number))
    return codes


def score(
    outcomes: Sequence[ExtractionOutcome], known_suppliers: frozenset[str]
) -> list[ScoredInvoice]:
    """Score every outcome (fields, rows, review reasons)."""
    review_codes = review_in_order(outcomes, known_suppliers)
    return [
        ScoredInvoice(
            outcome=outcome,
            field_correct=field_matches(outcome.case.expected, outcome.actual),
            items_correct=matching_line_items(outcome.case.expected, outcome.actual),
            items_expected=len(outcome.case.expected.line_items),
            review_codes=codes,
        )
        for outcome, codes in zip(outcomes, review_codes, strict=True)
    ]


def caught_for_the_right_reason(scored: ScoredInvoice) -> bool:
    error = scored.outcome.case.deliberate_error
    return error is not None and EXPECTED_REASON[error] in scored.review_codes


def false_alarms(scored: Sequence[ScoredInvoice]) -> list[ScoredInvoice]:
    """Correct invoices (no deliberate error) that were flagged anyway."""
    return [s for s in scored if s.outcome.case.deliberate_error is None and s.flagged]


def percent(part: int, whole: int) -> str:
    return "n/a" if whole == 0 else f"{100 * part / whole:.1f}%"


def format_report(scored: Sequence[ScoredInvoice], model_name: str, run_date: str) -> str:
    """The Markdown report for evals/reports/invoices.md."""
    total = len(scored)
    failed = [s for s in scored if s.outcome.actual is None]
    fields_right = sum(sum(s.field_correct.values()) for s in scored)
    fields_total = total * len(HEADER_FIELDS)
    items_right = sum(s.items_correct for s in scored)
    items_total = sum(s.items_expected for s in scored)
    exact = sum(1 for s in scored if s.fully_correct)
    bad = [s for s in scored if s.outcome.case.deliberate_error]
    caught = sum(1 for s in bad if caught_for_the_right_reason(s))
    alarms = false_alarms(scored)
    clean_count = total - len(bad)

    lines = [
        "# Invoice extraction eval (step 3.8)",
        "",
        f"- Model: `{model_name}` · run on {run_date}",
        f"- Invoices: {total} generated PDFs, 3 layouts "
        "(`data/invoices/`, answers in `ground_truth.json`)",
        f"- Extraction failures: {len(failed)}/{total}",
        f"- **Field accuracy: {fields_right}/{fields_total} "
        f"({percent(fields_right, fields_total)})**",
        f"- **Line-item match rate: {items_right}/{items_total} "
        f"({percent(items_right, items_total)})**",
        f"- Invoices fully right (every field and row): {exact}/{total}",
        f"- **Bad invoices caught for the right reason: {caught}/{len(bad)}**",
        f"- False alarms (correct invoices flagged): {len(alarms)}/{clean_count}",
        "",
        "Exact match on exact values: an amount off by one fils, or a name with one",
        "letter different, counts as wrong. Review uses the extracted values, reviewed",
        "in file order like real uploads (so #25 is a duplicate only if #19 was read",
        "right too).",
        "",
        "Limits: these are clean, text-based PDFs generated from 3 templates, so this",
        "measures the pipeline on known layouts, not real-world robustness. Real supplier",
        "invoices (scans, unusual layouts, discounts, multi-page) would score lower.",
        "",
        "## Per field",
        "",
        "| Field | Correct | Accuracy |",
        "|---|---|---|",
    ]
    for field in HEADER_FIELDS:
        right = sum(1 for s in scored if s.field_correct[field])
        lines.append(f"| {field} | {right}/{total} | {percent(right, total)} |")

    lines += [
        "",
        "## Per layout",
        "",
        "| Layout | Invoices | Field accuracy | Line items | Fully right |",
        "|---|---|---|---|---|",
    ]
    for layout in sorted({s.outcome.case.layout for s in scored}):
        group = [s for s in scored if s.outcome.case.layout == layout]
        group_fields = sum(sum(s.field_correct.values()) for s in group)
        group_items = sum(s.items_correct for s in group)
        group_items_total = sum(s.items_expected for s in group)
        lines.append(
            f"| {layout} | {len(group)} "
            f"| {percent(group_fields, len(group) * len(HEADER_FIELDS))} "
            f"| {group_items}/{group_items_total} "
            f"| {sum(1 for s in group if s.fully_correct)}/{len(group)} |"
        )

    lines += [
        "",
        "## Deliberately wrong invoices",
        "",
        "| File | Deliberate error | Must be flagged as | Flagged as | Caught |",
        "|---|---|---|---|---|",
    ]
    for s in bad:
        error = s.outcome.case.deliberate_error or ""
        flagged_as = ", ".join(s.review_codes) or "(ok)"
        mark = "yes" if caught_for_the_right_reason(s) else "**NO**"
        must_be = EXPECTED_REASON[error]
        lines.append(f"| {s.outcome.case.file} | {error} | {must_be} | {flagged_as} | {mark} |")

    lines += ["", "## False alarms", ""]
    if alarms:
        lines += ["| File | Flagged as |", "|---|---|"]
        lines += [f"| {s.outcome.case.file} | {', '.join(s.review_codes)} |" for s in alarms]
    else:
        lines.append("None: every correct invoice was reviewed `ok`.")

    lines += ["", "## Mismatches", ""]
    mismatches = mismatch_lines(scored)
    if not mismatches:
        lines.append("None: every field and every row was extracted exactly.")
    else:
        lines += ["| File | What | Expected | Got |", "|---|---|---|---|"]
        lines += mismatches[:MAX_MISMATCHES_IN_REPORT]
        if len(mismatches) > MAX_MISMATCHES_IN_REPORT:
            lines.append(f"| ... | {len(mismatches) - MAX_MISMATCHES_IN_REPORT} more | | |")
    return "\n".join(lines) + "\n"


def mismatch_lines(scored: Sequence[ScoredInvoice]) -> list[str]:
    """One table row per wrong field or row, for reading the failures by hand."""
    rows: list[str] = []
    for s in scored:
        case, actual = s.outcome.case, s.outcome.actual
        if actual is None:
            rows.append(f"| {case.file} | extraction failed | | {cell(s.outcome.error)} |")
            continue
        for field in HEADER_FIELDS:
            if not s.field_correct[field]:
                want, got = getattr(case.expected, field), getattr(actual, field)
                rows.append(f"| {case.file} | {field} | {cell(want)} | {cell(got)} |")
        if len(actual.line_items) != len(case.expected.line_items):
            rows.append(
                f"| {case.file} | row count | {len(case.expected.line_items)} "
                f"| {len(actual.line_items)} |"
            )
        for number, (want, got) in enumerate(
            zip(case.expected.line_items, actual.line_items, strict=False), start=1
        ):
            if want != got:
                rows.append(f"| {case.file} | row {number} | {cell(want)} | {cell(got)} |")
    return rows


def cell(value: object, limit: int = 120) -> str:
    """A value made safe for one Markdown table cell."""
    text = " ".join(str(value).split()).replace("|", "\\|")
    return text if len(text) <= limit else text[: limit - 3] + "..."
