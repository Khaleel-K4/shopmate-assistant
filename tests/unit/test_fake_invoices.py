"""Unit tests for the fake invoice data (no PDFs involved)."""

from collections import Counter

from shopmate.invoices.arithmetic import arithmetic_problems
from shopmate.invoices.fake_invoices import (
    FIRST_INVOICE_DATE,
    INVOICE_COUNT,
    LAST_INVOICE_DATE,
    generate_fake_invoices,
    to_ground_truth,
)
from shopmate.invoices.schemas import Invoice


def test_same_seed_gives_the_same_invoices() -> None:
    assert generate_fake_invoices(seed=7) == generate_fake_invoices(seed=7)


def test_different_seed_gives_different_invoices() -> None:
    assert generate_fake_invoices(seed=7) != generate_fake_invoices(seed=8)


def test_there_are_thirty_invoices_oldest_first() -> None:
    invoices = generate_fake_invoices()

    assert len(invoices) == INVOICE_COUNT == 30
    dates = [fake.invoice.invoice_date for fake in invoices]
    assert dates == sorted(dates)
    assert all(FIRST_INVOICE_DATE <= day <= LAST_INVOICE_DATE for day in dates)


def test_each_layout_is_used_equally() -> None:
    layouts = Counter(fake.supplier.layout for fake in generate_fake_invoices())

    assert layouts == {"classic": 10, "modern": 10, "local": 10}


def test_exactly_one_invoice_per_deliberate_error() -> None:
    errors = [fake.deliberate_error for fake in generate_fake_invoices() if fake.deliberate_error]

    assert sorted(errors) == ["duplicate_number", "wrong_line_math", "wrong_total"]


def test_the_three_errors_are_on_three_different_layouts() -> None:
    layouts = {fake.supplier.layout for fake in generate_fake_invoices() if fake.deliberate_error}

    assert layouts == {"classic", "modern", "local"}


def test_correct_invoices_add_up() -> None:
    for fake in generate_fake_invoices():
        if fake.deliberate_error in (None, "duplicate_number"):
            assert arithmetic_problems(fake.invoice) == [], fake.file_name


def test_wrong_total_is_caught_by_the_total_check_only() -> None:
    fake = next(f for f in generate_fake_invoices() if f.deliberate_error == "wrong_total")

    problems = arithmetic_problems(fake.invoice)

    assert len(problems) == 1
    assert problems[0].startswith("Total:")


def test_wrong_line_math_is_caught_by_the_line_check_only() -> None:
    fake = next(f for f in generate_fake_invoices() if f.deliberate_error == "wrong_line_math")

    problems = arithmetic_problems(fake.invoice)

    assert len(problems) == 1
    assert problems[0].startswith("Line ")


def test_only_the_duplicate_reuses_an_invoice_number() -> None:
    seen: set[tuple[str | None, str | None]] = set()
    duplicates = []
    for fake in generate_fake_invoices():
        key = (fake.invoice.supplier_name, fake.invoice.invoice_number)
        if key in seen:
            duplicates.append(fake.deliberate_error)
        seen.add(key)

    assert duplicates == ["duplicate_number"]


def test_every_line_has_an_item_code() -> None:
    for fake in generate_fake_invoices():
        assert len(fake.item_codes) == len(fake.invoice.line_items)


def test_ground_truth_round_trips_into_invoice_models() -> None:
    invoices = generate_fake_invoices()
    ground_truth = to_ground_truth(invoices)

    for fake, entry in zip(invoices, ground_truth["invoices"], strict=True):
        assert entry["file"] == fake.file_name
        assert Invoice.model_validate(entry["invoice"]) == fake.invoice


def test_ground_truth_writes_amounts_as_exact_strings() -> None:
    entry = to_ground_truth(generate_fake_invoices())["invoices"][0]

    total = entry["invoice"]["total"]
    assert isinstance(total, str)
    assert total.count(".") == 1 and len(total.split(".")[1]) == 3
