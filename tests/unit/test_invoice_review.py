"""Unit tests for the invoice review rules: one test (at least) per rule."""

from invoice_samples import make_invoice

from shopmate.invoices.fake_invoices import SUPPLIERS, generate_fake_invoices
from shopmate.invoices.review import (
    ReviewContext,
    ReviewResult,
    invoice_key,
    normalize_invoice_number,
    normalize_supplier_name,
    review_invoice,
)

SAMPLE_SUPPLIER = "Amman Electronics Trading Co."  # the supplier of make_invoice()
SAMPLE_NUMBER = "INV-2026-0042"


def context(
    known: set[str] | None = None, existing: set[tuple[str, str]] | None = None
) -> ReviewContext:
    """A review context; by default the sample supplier is known and nothing exists yet."""
    return ReviewContext(
        known_suppliers=frozenset({SAMPLE_SUPPLIER} if known is None else known),
        existing_invoice_keys=frozenset(existing or set()),
    )


def codes(result: ReviewResult) -> list[str]:
    return [reason.code for reason in result.reasons]


# --- A clean invoice ---


def test_correct_invoice_from_known_supplier_is_ok() -> None:
    result = review_invoice(make_invoice(), context())

    assert result.status == "ok"
    assert result.reasons == ()


# --- Rule: arithmetic ---


def test_sum_mismatch_needs_review() -> None:
    result = review_invoice(make_invoice(total="1100.000"), context())

    assert result.status == "needs_review"
    assert codes(result) == ["arithmetic"]
    assert result.reasons[0].message.startswith("Total:")


# --- Rule: missing fields ---


def test_each_missing_field_is_named() -> None:
    invoice = make_invoice(invoice_number=None, invoice_date=None, tax=None)

    result = review_invoice(invoice, context())

    assert result.status == "needs_review"
    assert codes(result) == ["missing_field"] * 3
    assert [reason.message for reason in result.reasons] == [
        "Missing invoice number",
        "Missing invoice date",
        "Missing tax amount",
    ]


def test_missing_supplier_is_reported_once_not_also_as_unknown() -> None:
    result = review_invoice(make_invoice(supplier_name=None), context())

    assert codes(result) == ["missing_field"]
    assert result.reasons[0].message == "Missing supplier name"


# --- Rule: duplicate number ---


def test_same_supplier_and_number_again_needs_review() -> None:
    already_saved = {invoice_key(SAMPLE_SUPPLIER, SAMPLE_NUMBER)}

    result = review_invoice(make_invoice(), context(existing=already_saved))

    assert result.status == "needs_review"
    assert codes(result) == ["duplicate_number"]
    assert "INV-2026-0042" in result.reasons[0].message


def test_duplicate_is_found_despite_case_and_spaces() -> None:
    already_saved = {invoice_key("amman electronics trading co", " inv-2026-0042 ")}

    result = review_invoice(make_invoice(), context(existing=already_saved))

    assert codes(result) == ["duplicate_number"]


def test_same_number_from_another_supplier_is_not_a_duplicate() -> None:
    already_saved = {invoice_key("Levant Gadget Distributors", SAMPLE_NUMBER)}

    result = review_invoice(make_invoice(), context(existing=already_saved))

    assert result.status == "ok"


def test_duplicate_check_is_skipped_without_a_number() -> None:
    already_saved = {invoice_key(SAMPLE_SUPPLIER, SAMPLE_NUMBER)}

    result = review_invoice(make_invoice(invoice_number=None), context(existing=already_saved))

    assert codes(result) == ["missing_field"]


# --- Rule: unknown supplier ---


def test_unknown_supplier_needs_review() -> None:
    result = review_invoice(make_invoice(), context(known={"Levant Gadget Distributors"}))

    assert result.status == "needs_review"
    assert codes(result) == ["unknown_supplier"]
    assert SAMPLE_SUPPLIER in result.reasons[0].message


def test_known_supplier_matches_despite_punctuation_case_and_spaces() -> None:
    invoice = make_invoice(supplier_name="AMMAN  electronics trading co")

    assert review_invoice(invoice, context()).status == "ok"


def test_look_alike_supplier_name_is_not_accepted() -> None:
    # One letter different: exactly the kind of fake supplier fuzzy matching would let in.
    invoice = make_invoice(supplier_name="Aman Electronics Trading Co.")

    assert codes(review_invoice(invoice, context())) == ["unknown_supplier"]


# --- Several rules at once ---


def test_all_reasons_are_reported_together() -> None:
    invoice = make_invoice(supplier_name="Unknown Traders", invoice_date=None, total="5.000")
    already_saved = {invoice_key("Unknown Traders", SAMPLE_NUMBER)}

    result = review_invoice(invoice, context(existing=already_saved))

    assert codes(result) == ["missing_field", "unknown_supplier", "duplicate_number", "arithmetic"]


# --- Normalizing ---


def test_supplier_names_ignore_case_punctuation_and_spaces() -> None:
    assert normalize_supplier_name(" Al-Noor  Electronics Trading Co. ") == (
        "al noor electronics trading co"
    )
    assert normalize_supplier_name("Aqaba Mobile & Accessories") == "aqaba mobile accessories"


def test_invoice_numbers_keep_dashes_and_slashes() -> None:
    assert normalize_invoice_number(" pds/26/1187 ") == "PDS/26/1187"
    assert normalize_invoice_number("12-3") != normalize_invoice_number("1-23")


# --- The 30 generated invoices, reviewed in order as the save step will do ---


def test_generated_invoices_flag_exactly_the_three_deliberate_errors() -> None:
    known = frozenset(supplier.name for supplier in SUPPLIERS)
    saved: set[tuple[str, str]] = set()
    flagged: dict[str, list[str]] = {}

    for fake in generate_fake_invoices():
        result = review_invoice(fake.invoice, ReviewContext(known, frozenset(saved)))
        if result.status == "needs_review":
            flagged[fake.file_name] = codes(result)
        assert fake.invoice.supplier_name and fake.invoice.invoice_number
        saved.add(invoice_key(fake.invoice.supplier_name, fake.invoice.invoice_number))

    assert flagged == {
        "invoice_09.pdf": ["arithmetic"],  # wrong_total
        "invoice_17.pdf": ["arithmetic"],  # wrong_line_math
        "invoice_25.pdf": ["duplicate_number"],
    }
