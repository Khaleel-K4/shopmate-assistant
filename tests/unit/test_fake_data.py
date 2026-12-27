"""Unit tests for the fake data generator. No database needed.

Totals are recomputed here independently instead of calling the generator's own
helpers, so a bug in those helpers can't hide itself.
"""

import re
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

import pytest

from shopmate.db.fake_data import (
    CITY_WEIGHTS,
    CUSTOMER_COUNT,
    INSTALLMENTS_MIN_TOTAL_JOD,
    ORDER_COUNT,
    REFERENCE_DATE,
    StoreData,
    generate_store_data,
)

# The same allowed values as the CHECK constraints in db/migrations/001_init.sql.
ALLOWED_STATUSES = {"pending", "processing", "shipped", "delivered", "cancelled", "returned"}
ALLOWED_PAYMENT_METHODS = {"cash_on_delivery", "card", "installments"}


@pytest.fixture(scope="module")
def data() -> StoreData:
    """Generate once and share between the tests in this file (it's read-only)."""
    return generate_store_data()


def test_same_seed_gives_identical_data(data: StoreData) -> None:
    assert generate_store_data() == data


def test_different_seed_gives_different_data(data: StoreData) -> None:
    assert generate_store_data(seed=7) != data


def test_counts(data: StoreData) -> None:
    assert len(data.customers) == CUSTOMER_COUNT
    assert len(data.orders) == ORDER_COUNT
    assert len(data.products) >= 50


def test_customer_emails_are_unique_and_fake(data: StoreData) -> None:
    emails = [customer.email for customer in data.customers]
    assert len(set(emails)) == len(emails)
    assert all(email.endswith("@example.com") for email in emails)


def test_customers_have_jordanian_mobiles_and_cities(data: StoreData) -> None:
    for customer in data.customers:
        assert re.fullmatch(r"07[789]\d{7}", customer.phone), customer.phone
        assert customer.city in CITY_WEIGHTS


def test_product_skus_are_unique_and_prices_positive(data: StoreData) -> None:
    skus = [product.sku for product in data.products]
    assert len(set(skus)) == len(skus)
    assert all(product.price_jod > 0 for product in data.products)


def test_every_order_total_adds_up(data: StoreData) -> None:
    for order in data.orders:
        subtotal = sum(item.quantity * item.unit_price_jod for item in order.items)
        tax = (subtotal * Decimal("0.16")).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)

        assert order.subtotal_jod == subtotal
        assert order.tax_jod == tax
        assert order.total_jod == order.subtotal_jod + order.tax_jod


def test_item_prices_match_the_catalog(data: StoreData) -> None:
    price_by_sku = {product.sku: product.price_jod for product in data.products}
    for order in data.orders:
        for item in order.items:
            assert item.unit_price_jod == price_by_sku[item.product_sku]


def test_orders_have_one_to_four_distinct_products(data: StoreData) -> None:
    for order in data.orders:
        skus = [item.product_sku for item in order.items]
        assert 1 <= len(skus) <= 4
        assert len(set(skus)) == len(skus), "same product twice in one order"
        assert all(item.quantity > 0 for item in order.items)


def test_orders_point_to_existing_customers_and_products(data: StoreData) -> None:
    """The in-memory version of a foreign key check."""
    emails = {customer.email for customer in data.customers}
    skus = {product.sku for product in data.products}
    for order in data.orders:
        assert order.customer_email in emails
        assert all(item.product_sku in skus for item in order.items)


def test_statuses_and_payment_methods_are_allowed(data: StoreData) -> None:
    assert {order.status for order in data.orders} <= ALLOWED_STATUSES
    assert {order.payment_method for order in data.orders} == ALLOWED_PAYMENT_METHODS


def test_installments_only_on_big_orders(data: StoreData) -> None:
    for order in data.orders:
        if order.payment_method == "installments":
            assert order.total_jod >= INSTALLMENTS_MIN_TOTAL_JOD


def test_order_dates_are_realistic(data: StoreData) -> None:
    joined_at = {customer.email: customer.created_at for customer in data.customers}
    for order in data.orders:
        assert REFERENCE_DATE - timedelta(days=365) <= order.created_at <= REFERENCE_DATE
        assert order.created_at >= joined_at[order.customer_email]


def test_orders_are_sorted_oldest_first(data: StoreData) -> None:
    dates = [order.created_at for order in data.orders]
    assert dates == sorted(dates)


def test_old_orders_are_finished(data: StoreData) -> None:
    for order in data.orders:
        if REFERENCE_DATE - order.created_at >= timedelta(days=7):
            assert order.status in {"delivered", "cancelled", "returned"}


def test_some_orders_are_still_on_their_way(data: StoreData) -> None:
    """The support chat demo needs orders to ask 'where is my order?' about."""
    in_transit = [o for o in data.orders if o.status in {"pending", "processing", "shipped"}]
    assert len(in_transit) >= 5
