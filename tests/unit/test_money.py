"""Unit tests for the JOD money helpers."""

from decimal import Decimal

from shopmate.money import line_total, round_to_fils, sales_tax


def test_rounds_to_three_decimals() -> None:
    assert round_to_fils(Decimal("12.34567")) == Decimal("12.346")
    assert round_to_fils(Decimal("12.3454")) == Decimal("12.345")


def test_half_fils_rounds_up_not_to_even() -> None:
    # Banker's rounding would give 0.002 here (2 is even). A bill should say 0.003.
    assert round_to_fils(Decimal("0.0025")) == Decimal("0.003")


def test_sales_tax_is_sixteen_percent() -> None:
    assert sales_tax(Decimal("100.000")) == Decimal("16.000")
    assert sales_tax(Decimal("18.500")) == Decimal("2.960")


def test_sales_tax_is_rounded_to_fils() -> None:
    # 4.503 * 0.16 = 0.72048
    assert sales_tax(Decimal("4.503")) == Decimal("0.720")


def test_line_total() -> None:
    assert line_total(3, Decimal("4.500")) == Decimal("13.500")
