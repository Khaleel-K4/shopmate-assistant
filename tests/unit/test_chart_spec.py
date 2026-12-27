"""Unit tests for the chart choice (analytics/chart_spec.py).

Each "table" test starts from a result that DOES get a chart (the two results below)
and breaks exactly one thing. So it can only pass because of the rule it is about,
not by accident (for example because it also had a single row).
"""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest

from shopmate.analytics.chart_spec import MAX_BARS, TABLE_ONLY, ChartSpec, choose_chart

# "Which categories bring in the most revenue?"
BY_CATEGORY_COLUMNS = ("category", "revenue_jod")
BY_CATEGORY_ROWS = (
    ("phones", Decimal("12500.500")),
    ("laptops", Decimal("9800.000")),
    ("audio", Decimal("2100.250")),
)

# "How many orders did we get each month?" (date_trunc gives a timestamp)
BY_MONTH_COLUMNS = ("month", "orders")
BY_MONTH_ROWS = (
    (datetime(2026, 8, 1, tzinfo=UTC), 41),
    (datetime(2026, 9, 1, tzinfo=UTC), 38),
    (datetime(2026, 10, 1, tzinfo=UTC), 45),
)


def text_rows(count: int) -> tuple[tuple[str, int], ...]:
    """`count` rows with distinct text labels, e.g. ("product 1", 1)."""
    return tuple((f"product {number}", number) for number in range(1, count + 1))


def daily_rows(count: int) -> tuple[tuple[date, int], ...]:
    """`count` rows, one per day from 2026-10-01."""
    first_day = date(2026, 10, 1)
    return tuple((first_day + timedelta(days=offset), offset) for offset in range(count))


# --- Results that get a chart -----------------------------------------------------------


def test_a_text_label_and_a_number_make_a_bar_chart() -> None:
    chart = choose_chart(BY_CATEGORY_COLUMNS, BY_CATEGORY_ROWS)

    assert chart == ChartSpec(kind="bar", x="category", y="revenue_jod")


def test_a_timestamp_label_and_a_number_make_a_line_chart() -> None:
    chart = choose_chart(BY_MONTH_COLUMNS, BY_MONTH_ROWS)

    assert chart == ChartSpec(kind="line", x="month", y="orders")


def test_a_date_label_makes_a_line_chart_too() -> None:
    chart = choose_chart(("invoice_date", "invoices"), daily_rows(3))

    assert chart == ChartSpec(kind="line", x="invoice_date", y="invoices")


def test_the_label_may_come_after_the_number() -> None:
    swapped_rows = tuple((amount, category) for category, amount in BY_CATEGORY_ROWS)

    chart = choose_chart(("revenue_jod", "category"), swapped_rows)

    assert chart == ChartSpec(kind="bar", x="category", y="revenue_jod")


@pytest.mark.parametrize("number", [7, 7.5, Decimal("7.500")])
def test_int_float_and_decimal_all_count_as_numbers(number: Any) -> None:
    rows = (("phones", number), ("laptops", number))

    assert choose_chart(BY_CATEGORY_COLUMNS, rows).kind == "bar"


def test_two_rows_are_enough_for_a_chart() -> None:
    assert choose_chart(BY_CATEGORY_COLUMNS, BY_CATEGORY_ROWS[:2]).kind == "bar"


def test_exactly_max_bars_rows_is_still_a_bar_chart() -> None:
    assert choose_chart(("product", "units"), text_rows(MAX_BARS)).kind == "bar"


def test_the_bar_limit_does_not_apply_to_line_charts() -> None:
    # A month of daily values: too many for bars, fine as a line.
    assert choose_chart(("day", "orders"), daily_rows(31)).kind == "line"


# --- Rule 1: exactly 2 columns with different names -----------------------------------


def test_a_third_column_means_table_only() -> None:
    columns = (*BY_CATEGORY_COLUMNS, "orders")
    rows = tuple((*row, 10) for row in BY_CATEGORY_ROWS)

    assert choose_chart(columns, rows) == TABLE_ONLY


def test_a_single_column_means_table_only() -> None:
    rows = tuple((amount,) for _, amount in BY_CATEGORY_ROWS)

    assert choose_chart(("revenue_jod",), rows) == TABLE_ONLY


def test_two_columns_with_the_same_name_mean_table_only() -> None:
    assert choose_chart(("value", "value"), BY_CATEGORY_ROWS) == TABLE_ONLY


# --- Rule 2: at least 2 rows ----------------------------------------------------------


@pytest.mark.parametrize("row_count", [0, 1])
def test_fewer_than_two_rows_mean_table_only(row_count: int) -> None:
    assert choose_chart(BY_CATEGORY_COLUMNS, BY_CATEGORY_ROWS[:row_count]) == TABLE_ONLY


# --- Rule 3: no missing values --------------------------------------------------------


def test_a_missing_label_means_table_only() -> None:
    rows = (*BY_CATEGORY_ROWS, (None, Decimal("10.000")))

    assert choose_chart(BY_CATEGORY_COLUMNS, rows) == TABLE_ONLY


def test_a_missing_number_means_table_only() -> None:
    rows = (*BY_CATEGORY_ROWS, ("tvs", None))

    assert choose_chart(BY_CATEGORY_COLUMNS, rows) == TABLE_ONLY


# --- Rule 4: one number column and one label column -----------------------------------


def test_two_number_columns_mean_table_only() -> None:
    # e.g. product_id + revenue: drawing ids as labels would be meaningless.
    rows = ((101, Decimal("12500.500")), (102, Decimal("9800.000")))

    assert choose_chart(("product_id", "revenue_jod"), rows) == TABLE_ONLY


def test_two_text_columns_mean_table_only() -> None:
    rows = (("Apple iPhone 16 128GB", "phones"), ("Sony WH-1000XM5", "audio"))

    assert choose_chart(("name", "category"), rows) == TABLE_ONLY


def test_booleans_are_not_numbers() -> None:
    rows = (("phones", True), ("laptops", False))

    assert choose_chart(("category", "in_stock"), rows) == TABLE_ONLY


def test_booleans_are_not_labels() -> None:
    rows = ((True, 70), (False, 12))

    assert choose_chart(("in_stock", "products"), rows) == TABLE_ONLY


def test_a_duration_is_not_a_number() -> None:
    rows = (("Amman", timedelta(days=2)), ("Irbid", timedelta(days=3)))

    assert choose_chart(("city", "avg_delivery_time"), rows) == TABLE_ONLY


# --- Rule 5: every label once ---------------------------------------------------------


def test_a_repeated_text_label_means_table_only() -> None:
    # e.g. supplier + count with one row per status: the same supplier twice.
    rows = (*BY_CATEGORY_ROWS, ("phones", Decimal("300.000")))

    assert choose_chart(BY_CATEGORY_COLUMNS, rows) == TABLE_ONLY


def test_a_repeated_date_label_means_table_only() -> None:
    rows = (*BY_MONTH_ROWS, (datetime(2026, 10, 1, tzinfo=UTC), 7))

    assert choose_chart(BY_MONTH_COLUMNS, rows) == TABLE_ONLY


# --- Rule 7: not too many bars --------------------------------------------------------


def test_more_than_max_bars_rows_mean_table_only() -> None:
    assert choose_chart(("product", "units"), text_rows(MAX_BARS + 1)) == TABLE_ONLY
