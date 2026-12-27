"""Unit tests for scoring invoice extraction (no LLM: "extractions" are built by hand)."""

from decimal import Decimal
from pathlib import Path

from shopmate.invoices.accuracy import (
    HEADER_FIELDS,
    ExtractionOutcome,
    InvoiceCase,
    caught_for_the_right_reason,
    cell,
    false_alarms,
    field_matches,
    format_report,
    load_cases,
    matching_line_items,
    score,
)
from shopmate.invoices.fake_invoices import SUPPLIERS, generate_fake_invoices
from shopmate.invoices.schemas import Invoice

GROUND_TRUTH = Path(__file__).resolve().parents[2] / "data" / "invoices" / "ground_truth.json"
KNOWN = frozenset(supplier.name for supplier in SUPPLIERS)


def cases() -> list[InvoiceCase]:
    return load_cases(GROUND_TRUTH)


def perfect(all_cases: list[InvoiceCase]) -> list[ExtractionOutcome]:
    """What a flawless extractor would return: exactly the ground truth."""
    return [ExtractionOutcome(case, case.expected) for case in all_cases]


def replace_actual(
    outcomes: list[ExtractionOutcome], file: str, actual: Invoice | None, error: str | None = None
) -> list[ExtractionOutcome]:
    return [
        ExtractionOutcome(o.case, actual, error) if o.case.file == file else o for o in outcomes
    ]


def test_ground_truth_loads_into_thirty_cases_matching_the_generator() -> None:
    loaded = cases()

    assert len(loaded) == 30
    assert [c.expected for c in loaded] == [f.invoice for f in generate_fake_invoices()]
    assert [c.deliberate_error for c in loaded if c.deliberate_error] == [
        "wrong_total",
        "wrong_line_math",
        "duplicate_number",
    ]


def test_perfect_extraction_scores_everything_right() -> None:
    scored = score(perfect(cases()), KNOWN)

    assert all(s.fully_correct for s in scored)
    assert all(caught_for_the_right_reason(s) for s in scored if s.outcome.case.deliberate_error)
    assert false_alarms(scored) == []


def test_one_wrong_field_is_counted_for_that_field_only() -> None:
    case = cases()[0]
    wrong = case.expected.model_copy(update={"total": case.expected.total + Decimal("0.001")})

    matches = field_matches(case.expected, wrong)

    assert matches["total"] is False
    assert sum(matches.values()) == len(HEADER_FIELDS) - 1


def test_failed_extraction_counts_everything_wrong() -> None:
    case = cases()[0]

    assert not any(field_matches(case.expected, None).values())
    assert matching_line_items(case.expected, None) == 0


def test_line_items_are_compared_row_by_row() -> None:
    case = next(c for c in cases() if len(c.expected.line_items) >= 3)
    items = case.expected.line_items
    one_row_wrong = [items[0], items[1].model_copy(update={"quantity": 99}), *items[2:]]
    last_row_missing = items[:-1]

    assert matching_line_items(case.expected, case.expected) == len(items)
    assert (
        matching_line_items(
            case.expected, case.expected.model_copy(update={"line_items": one_row_wrong})
        )
        == len(items) - 1
    )
    assert (
        matching_line_items(
            case.expected, case.expected.model_copy(update={"line_items": last_row_missing})
        )
        == len(items) - 1
    )


def test_bad_invoice_flagged_for_another_reason_is_not_caught() -> None:
    all_cases = cases()
    bad = next(c for c in all_cases if c.deliberate_error == "wrong_total")
    # Total "read" correctly as the right sum (so arithmetic is fine) but no supplier:
    # flagged, yes, but as missing_field, not for the wrong total.
    misread = bad.expected.model_copy(
        update={"total": bad.expected.subtotal + bad.expected.tax, "supplier_name": None}
    )

    scored = score(replace_actual(perfect(all_cases), bad.file, misread), KNOWN)

    flagged = next(s for s in scored if s.outcome.case.file == bad.file)
    assert flagged.flagged
    assert not caught_for_the_right_reason(flagged)


def test_duplicate_is_only_caught_if_the_earlier_invoice_was_read_right() -> None:
    all_cases = cases()
    duplicate = next(c for c in all_cases if c.deliberate_error == "duplicate_number")
    original = next(
        c
        for c in all_cases
        if c.expected.invoice_number == duplicate.expected.invoice_number and c is not duplicate
    )
    misread_original = original.expected.model_copy(update={"invoice_number": "INV-2026-0961"})

    scored = score(replace_actual(perfect(all_cases), original.file, misread_original), KNOWN)

    assert not caught_for_the_right_reason(
        next(s for s in scored if s.outcome.case.file == duplicate.file)
    )


def test_failed_extraction_is_not_reviewed() -> None:
    all_cases = cases()
    scored = score(replace_actual(perfect(all_cases), all_cases[0].file, None, "bad JSON"), KNOWN)

    assert scored[0].review_codes == ()
    assert not scored[0].fully_correct


def test_correct_invoice_flagged_is_a_false_alarm() -> None:
    all_cases = cases()
    clean = all_cases[0]
    unknown_supplier = clean.expected.model_copy(update={"supplier_name": "Someone Else Ltd"})

    scored = score(replace_actual(perfect(all_cases), clean.file, unknown_supplier), KNOWN)

    assert [s.outcome.case.file for s in false_alarms(scored)] == [clean.file]


def test_report_has_the_headline_numbers() -> None:
    report = format_report(score(perfect(cases()), KNOWN), "test-model", "2026-11-10")

    assert "Model: `test-model`" in report
    assert "Field accuracy: 210/210 (100.0%)" in report
    assert "Bad invoices caught for the right reason: 3/3" in report
    assert "False alarms (correct invoices flagged): 0/27" in report
    assert "None: every field and every row was extracted exactly." in report


def test_report_lists_each_mismatch() -> None:
    all_cases = cases()
    first = all_cases[0]
    wrong = first.expected.model_copy(update={"invoice_number": "INV-2026-0119"})

    report = format_report(
        score(replace_actual(perfect(all_cases), first.file, wrong), KNOWN), "m", "d"
    )

    assert f"| {first.file} | invoice_number | INV-2026-0118 | INV-2026-0119 |" in report


def test_table_cells_escape_pipes_and_newlines() -> None:
    assert cell("a|b\nc") == "a\\|b c"
    assert cell("x" * 200).endswith("...")
