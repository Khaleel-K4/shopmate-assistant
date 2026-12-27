"""Unit tests for the invoice Pydantic models: types and shape, not arithmetic."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from invoice_samples import make_invoice, valid_invoice_data
from pydantic import ValidationError

from shopmate.invoices.schemas import Invoice


def invoice_with_line_change(**changes: Any) -> dict[str, Any]:
    """The valid sample data with fields of the first line item replaced."""
    data = valid_invoice_data()
    data["line_items"][0].update(changes)
    return data


def test_valid_invoice_parses_into_exact_types() -> None:
    invoice = make_invoice()

    assert invoice.supplier_name == "Amman Electronics Trading Co."
    assert invoice.invoice_date == date(2026, 11, 3)
    assert invoice.total == Decimal("1065.750")
    assert invoice.line_items[1].unit_price == Decimal("3.750")
    assert isinstance(invoice.line_items[0].quantity, int)


def test_json_numbers_become_exact_decimals() -> None:
    # The LLM returns JSON, where 3.75 is a number. It must become Decimal("3.75"),
    # not the float 3.749999... that binary floating point would store.
    json_text = """{
        "currency": "JOD",
        "line_items": [
            {"description": "HDMI cable", "quantity": 5, "unit_price": 3.75, "line_total": 18.75}
        ],
        "subtotal": 18.75, "tax": 3.0, "total": 21.75
    }"""

    invoice = Invoice.model_validate_json(json_text)

    assert invoice.line_items[0].unit_price == Decimal("3.75")
    assert invoice.total == Decimal("21.75")


def test_text_fields_are_stripped() -> None:
    invoice = make_invoice(supplier_name="  Amman Electronics  ", invoice_number=" INV-7 ")

    assert invoice.supplier_name == "Amman Electronics"
    assert invoice.invoice_number == "INV-7"


@pytest.mark.parametrize("field", ["supplier_name", "invoice_number", "invoice_date"])
@pytest.mark.parametrize("missing_value", [None, "", "   "])
def test_missing_header_text_becomes_none(field: str, missing_value: str | None) -> None:
    # A missing field is kept as None for the review step, not rejected.
    invoice = make_invoice(**{field: missing_value})

    assert getattr(invoice, field) is None


@pytest.mark.parametrize("field", ["supplier_name", "invoice_number", "invoice_date"])
def test_header_fields_may_be_absent(field: str) -> None:
    data = valid_invoice_data()
    del data[field]

    invoice = Invoice.model_validate(data)

    assert getattr(invoice, field) is None


@pytest.mark.parametrize("field", ["subtotal", "tax", "total"])
def test_missing_amounts_become_none(field: str) -> None:
    invoice = make_invoice(**{field: None})

    assert getattr(invoice, field) is None


def test_other_currency_is_rejected() -> None:
    with pytest.raises(ValidationError, match="currency"):
        make_invoice(currency="USD")


def test_invalid_date_is_rejected() -> None:
    with pytest.raises(ValidationError, match="invoice_date"):
        make_invoice(invoice_date="2026-02-30")


def test_invoice_without_line_items_is_rejected() -> None:
    with pytest.raises(ValidationError, match="line_items"):
        make_invoice(line_items=[])


def test_amount_with_four_decimals_is_rejected() -> None:
    # JOD has 3 decimals (fils). A 4th digit means a misread, so we don't round it away.
    with pytest.raises(ValidationError, match="total"):
        make_invoice(total="1065.7501")


def test_amount_too_large_for_the_database_is_rejected() -> None:
    # NUMERIC(10,3) holds at most 9,999,999.999.
    with pytest.raises(ValidationError, match="total"):
        make_invoice(total="10000000.000")


def test_negative_amount_is_rejected() -> None:
    with pytest.raises(ValidationError, match="tax"):
        make_invoice(tax="-1.000")


@pytest.mark.parametrize("quantity", [0, -1, 1.5])
def test_quantity_must_be_a_positive_whole_number(quantity: float) -> None:
    with pytest.raises(ValidationError, match="quantity"):
        Invoice.model_validate(invoice_with_line_change(quantity=quantity))


@pytest.mark.parametrize("unit_price", ["0", "-450.000"])
def test_unit_price_must_be_positive(unit_price: str) -> None:
    with pytest.raises(ValidationError, match="unit_price"):
        Invoice.model_validate(invoice_with_line_change(unit_price=unit_price))


def test_line_item_needs_a_description() -> None:
    with pytest.raises(ValidationError, match="description"):
        Invoice.model_validate(invoice_with_line_change(description="  "))


def test_wrong_arithmetic_still_parses() -> None:
    # Arithmetic is checked separately (arithmetic.py), so a wrong total is kept,
    # not lost: staff must still see it as needs_review.
    invoice = make_invoice(total="9999.000")

    assert invoice.total == Decimal("9999.000")
