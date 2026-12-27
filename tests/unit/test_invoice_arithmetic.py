"""Unit tests for the invoice arithmetic checks."""

from invoice_samples import make_invoice, valid_invoice_data

from shopmate.invoices.arithmetic import arithmetic_problems
from shopmate.invoices.schemas import Invoice


def test_correct_invoice_has_no_problems() -> None:
    assert arithmetic_problems(make_invoice()) == []


def test_wrong_line_math_is_reported_once() -> None:
    data = valid_invoice_data()
    # 2 x 450.000 is 900.000, not 950.000. Subtotal is also bumped to match the printed
    # lines, so only the line itself is wrong.
    data["line_items"][0]["line_total"] = "950.000"
    data["subtotal"] = "968.750"
    data["tax"] = "155.000"
    data["total"] = "1123.750"

    problems = arithmetic_problems(Invoice.model_validate(data))

    assert problems == [
        'Line 1 (Samsung 55" TV): 2 x 450.000 = 900.000, but the invoice says 950.000'
    ]


def test_wrong_subtotal_is_reported() -> None:
    problems = arithmetic_problems(
        make_invoice(subtotal="920.000", tax="147.200", total="1067.200")
    )

    assert problems == ["Subtotal: the line totals add up to 918.750, but the invoice says 920.000"]


def test_wrong_tax_is_reported() -> None:
    problems = arithmetic_problems(make_invoice(tax="140.000", total="1058.750"))

    assert problems == ["Tax: 16% of 918.750 is 147.000, but the invoice says 140.000"]


def test_wrong_total_is_reported() -> None:
    problems = arithmetic_problems(make_invoice(total="1100.000"))

    assert problems == ["Total: 918.750 + 147.000 tax = 1065.750, but the invoice says 1100.000"]


def test_several_mistakes_are_all_reported() -> None:
    problems = arithmetic_problems(make_invoice(tax="140.000", total="1100.000"))

    assert len(problems) == 2
    assert problems[0].startswith("Tax:")
    assert problems[1].startswith("Total:")


def test_rounding_difference_within_ten_fils_is_accepted() -> None:
    # A supplier that rounds differently can be a few fils off. 10 fils is the limit.
    assert arithmetic_problems(make_invoice(total="1065.755")) == []
    assert arithmetic_problems(make_invoice(total="1065.760")) == []


def test_difference_above_ten_fils_is_reported() -> None:
    problems = arithmetic_problems(make_invoice(total="1065.761"))

    assert len(problems) == 1
    assert problems[0].startswith("Total:")


def test_checks_needing_a_missing_amount_are_skipped() -> None:
    # Missing numbers are the missing-field rule's job (3.4); arithmetic can't call
    # a number "wrong" if it isn't there.
    assert arithmetic_problems(make_invoice(subtotal=None)) == []
    assert arithmetic_problems(make_invoice(tax=None)) == []
    assert arithmetic_problems(make_invoice(total=None)) == []


def test_line_check_still_runs_when_totals_are_missing() -> None:
    data = valid_invoice_data()
    data["line_items"][1]["line_total"] = "20.000"
    data["subtotal"] = None
    data["tax"] = None
    data["total"] = None

    problems = arithmetic_problems(Invoice.model_validate(data))

    assert problems == ["Line 2 (HDMI cable 2m): 5 x 3.750 = 18.750, but the invoice says 20.000"]
