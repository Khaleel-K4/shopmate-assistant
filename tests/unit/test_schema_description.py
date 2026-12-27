"""Unit tests for shopmate.analytics.schema_description (no database, no LLM).

The description is what the model learns the data from, so it is held to the code:
the guard's view list, the seed data's values, and the guard itself for every example.
Matching the real database columns is checked in
tests/integration/test_schema_description_db.py.
"""

from datetime import date

import pytest

from shopmate.analytics.schema_description import (
    CATEGORIES,
    CITIES,
    EXAMPLES,
    ORDER_STATUSES,
    PAYMENT_METHODS,
    STORE_TODAY,
    VIEWS,
    Example,
    describe_schema,
)
from shopmate.analytics.sql_guard import ALLOWED_VIEWS, check_sql
from shopmate.db.fake_data import CITY_WEIGHTS, DEFAULT_PRODUCTS_CSV
from shopmate.db.migrations import DEFAULT_MIGRATIONS_DIR
from shopmate.rag.language import is_arabic


def test_every_view_the_guard_allows_is_described_once() -> None:
    assert [view.name for view in VIEWS] == list(ALLOWED_VIEWS)


def test_every_column_has_a_type_and_a_meaning() -> None:
    for view in VIEWS:
        assert view.purpose
        for column in view.columns:
            assert column.type, f"{view.name}.{column.name} has no type"
            assert column.meaning, f"{view.name}.{column.name} has no meaning"


@pytest.mark.parametrize("example", EXAMPLES, ids=lambda example: example.question)
def test_every_example_passes_the_sql_guard(example: Example) -> None:
    check_sql(example.sql)  # raises UnsafeSqlError if the example teaches unsafe SQL


def test_examples_include_arabic_questions() -> None:
    arabic = [example for example in EXAMPLES if is_arabic(example.question)]
    assert len(arabic) >= 2


def test_examples_were_written_for_the_store_date() -> None:
    # The examples and the date rule say DATE '2026-10-01' for "last month". If the
    # seed's reference date ever moves, they must be rewritten with it.
    assert STORE_TODAY.isoformat() == "2026-11-01"


def test_description_lists_every_view_and_column() -> None:
    text = describe_schema()
    for view in VIEWS:
        assert f"analytics.{view.name}:" in text
        for column in view.columns:
            assert f"- {column.name} ({column.type})" in text


def test_today_comes_from_the_caller() -> None:
    text = describe_schema(today=date(2027, 1, 15))
    assert "Today's date is 2027-01-15." in text


def test_categories_match_the_seed_products() -> None:
    csv_text = DEFAULT_PRODUCTS_CSV.read_text(encoding="utf-8")
    for category in CATEGORIES:
        assert f",{category}," in csv_text, f"no product in category {category!r}"


def test_cities_match_the_seed_cities() -> None:
    assert sorted(CITIES) == sorted(CITY_WEIGHTS)


def test_statuses_and_payment_methods_match_the_schema() -> None:
    init_sql = (DEFAULT_MIGRATIONS_DIR / "001_init.sql").read_text(encoding="utf-8")
    for value in ORDER_STATUSES + PAYMENT_METHODS:
        assert f"'{value}'" in init_sql, f"{value!r} is not an allowed value in 001_init.sql"
