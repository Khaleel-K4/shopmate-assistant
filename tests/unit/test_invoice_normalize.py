"""Unit tests for turning as-printed invoice text into exact values."""

from decimal import Decimal

import pytest

from shopmate.invoices.normalize import normalize_currency, parse_amount


@pytest.mark.parametrize(
    ("printed", "expected"),
    [
        ("1,065.750", "1065.750"),  # classic / modern layout
        ("JOD 2,851.094", "2851.094"),  # modern "Amount due"
        ("6078.420 JD", "6078.420"),  # local layout
        ("  918.75 ", "918.75"),
        ("12", "12"),
        ("1,234,567.891", "1234567.891"),
        ("150.000 د.أ", "150.000"),
    ],
)
def test_amounts_in_every_printed_format_are_read_exactly(printed: str, expected: str) -> None:
    assert parse_amount(printed) == Decimal(expected)


@pytest.mark.parametrize("missing", [None, "", "   "])
def test_missing_amount_is_none(missing: str | None) -> None:
    assert parse_amount(missing) is None


@pytest.mark.parametrize("unreadable", ["abc", "12,5O0", "-5.000", "1.2.3", "$100", "JOD"])
def test_unreadable_amount_raises_instead_of_becoming_none(unreadable: str) -> None:
    with pytest.raises(ValueError, match="Can't read the amount"):
        parse_amount(unreadable)


def test_extra_decimals_are_kept_for_the_model_to_reject() -> None:
    # Not rounded here: Invoice rejects a 4th decimal, so the misread is caught.
    assert parse_amount("1065.7501") == Decimal("1065.7501")


@pytest.mark.parametrize("printed", ["JOD", "jod", "JD", " Jd ", "Jordanian Dinar", "د.أ"])
def test_every_spelling_of_the_dinar_becomes_jod(printed: str) -> None:
    assert normalize_currency(printed) == "JOD"


@pytest.mark.parametrize("missing", [None, "", "  "])
def test_missing_currency_means_jod(missing: str | None) -> None:
    assert normalize_currency(missing) == "JOD"


@pytest.mark.parametrize("foreign", ["USD", "EUR", "$"])
def test_other_currencies_are_rejected(foreign: str) -> None:
    with pytest.raises(ValueError, match="Unsupported currency"):
        normalize_currency(foreign)
