"""Generate the fake store data: customers, products and orders.

This module only *builds* the data in memory and never touches the database (that's
seed.py). Keeping the two apart means the rules ("totals add up", "installments only
on big orders") can be unit tested in milliseconds without a database.

Same seed -> exactly the same data, every time, on every machine. Two things make that
true: one `random.Random(seed)` object used for every random choice, and a fixed
REFERENCE_DATE instead of "today". Phase 3 evaluates "ask your data" against questions
with known answers ("revenue in Irbid last quarter"), and those answers only stay
correct if the data never changes.
"""

import csv
import random
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from shopmate.money import line_total, sales_tax

DEFAULT_SEED = 42
# "Now" from the data's point of view. Orders fall in the 12 months before this.
REFERENCE_DATE = datetime(2026, 11, 1, tzinfo=UTC)

CUSTOMER_COUNT = 50
ORDER_COUNT = 300

# src/shopmate/db/fake_data.py -> parents[3] is the repository root.
DEFAULT_PRODUCTS_CSV = Path(__file__).resolve().parents[3] / "data" / "seed" / "products.csv"

# Installments are only offered from this order total upward (matches the policy docs).
INSTALLMENTS_MIN_TOTAL_JOD = Decimal("200.000")

# Share of orders placed in the last 7 days. With dates spread evenly over a year,
# only ~6 orders would be recent, and the demo needs orders that are still on their
# way ("where is my order?").
RECENT_ORDER_SHARE = 0.10

# Rough population weights: most customers are in Amman, then Irbid and Zarqa.
CITY_WEIGHTS = {
    "Amman": 40,
    "Irbid": 14,
    "Zarqa": 12,
    "Aqaba": 6,
    "Salt": 5,
    "Madaba": 5,
    "Jerash": 4,
    "Mafraq": 4,
    "Karak": 4,
    "Ajloun": 2,
    "Ma'an": 2,
    "Tafilah": 2,
}

MALE_FIRST_NAMES = [
    "Mohammad", "Ahmad", "Omar", "Khaled", "Yousef", "Ali", "Hamza", "Zaid", "Laith",
    "Faris", "Tareq", "Rami", "Hasan", "Ibrahim", "Mahmoud", "Saif", "Anas", "Bilal",
]  # fmt: skip
FEMALE_FIRST_NAMES = [
    "Sara", "Lina", "Rana", "Dana", "Hala", "Noor", "Leen", "Rawan", "Aya", "Maryam",
    "Farah", "Haneen", "Ruba", "Shatha", "Yara", "Dima", "Reem", "Tala",
]  # fmt: skip
FAMILY_NAMES = [
    "Obeidat", "Tarawneh", "Majali", "Al-Zoubi", "Haddad", "Khasawneh", "Nsour",
    "Batayneh", "Rawashdeh", "Smadi", "Shdeifat", "Hijazi", "Qudah", "Momani",
    "Bani Hani", "Jaradat", "Masri", "Awad", "Hamdan", "Darwish", "Khatib", "Saleh",
]  # fmt: skip


@dataclass(frozen=True)
class FakeCustomer:
    full_name: str
    email: str  # unique, so orders can refer to their customer by it
    phone: str
    city: str
    created_at: datetime


@dataclass(frozen=True)
class FakeProduct:
    sku: str  # unique, so order items can refer to their product by it
    name: str
    category: str
    price_jod: Decimal
    stock_qty: int


@dataclass(frozen=True)
class FakeOrderItem:
    product_sku: str
    quantity: int
    unit_price_jod: Decimal


@dataclass(frozen=True)
class FakeOrder:
    customer_email: str
    status: str
    payment_method: str
    shipping_city: str
    created_at: datetime
    items: tuple[FakeOrderItem, ...]
    subtotal_jod: Decimal
    tax_jod: Decimal
    total_jod: Decimal


@dataclass(frozen=True)
class StoreData:
    customers: list[FakeCustomer]
    products: list[FakeProduct]
    orders: list[FakeOrder]  # sorted oldest first, so order IDs grow with time


def generate_store_data(
    seed: int = DEFAULT_SEED, products_csv: Path = DEFAULT_PRODUCTS_CSV
) -> StoreData:
    """Build the whole fake store. Calling it twice with the same seed gives equal data."""
    rng = random.Random(seed)
    customers = make_customers(rng, CUSTOMER_COUNT)
    products = load_products(rng, products_csv)
    orders = [make_order(rng, rng.choice(customers), products) for _ in range(ORDER_COUNT)]
    orders.sort(key=lambda order: order.created_at)
    return StoreData(customers=customers, products=products, orders=orders)


def make_customers(rng: random.Random, count: int) -> list[FakeCustomer]:
    """Make `count` customers with Jordanian names, cities and mobile numbers."""
    customers = []
    for number in range(1, count + 1):
        first_names = rng.choice([MALE_FIRST_NAMES, FEMALE_FIRST_NAMES])
        first_name = rng.choice(first_names)
        family_name = rng.choice(FAMILY_NAMES)
        customers.append(
            FakeCustomer(
                full_name=f"{first_name} {family_name}",
                email=make_email(first_name, family_name, number),
                phone=make_jordanian_mobile(rng),
                city=pick_weighted(rng, CITY_WEIGHTS),
                # Joined between 2 years and 1 month before the reference date.
                created_at=random_moment(
                    rng,
                    REFERENCE_DATE - timedelta(days=730),
                    REFERENCE_DATE - timedelta(days=30),
                ),
            )
        )
    return customers


def make_email(first_name: str, family_name: str, number: int) -> str:
    """Build e.g. 'omar.alzoubi07@example.com'.

    The number keeps emails unique even when two customers share a name. example.com
    is reserved for documentation, so a fake address can never reach a real person.
    """
    family_part = "".join(char for char in family_name.lower() if char.isalpha())
    return f"{first_name.lower()}.{family_part}{number:02d}@example.com"


def make_jordanian_mobile(rng: random.Random) -> str:
    """Return a number in the local mobile format: 077/078/079 + 7 digits."""
    prefix = rng.choice(["077", "078", "079"])
    digits = "".join(str(rng.randint(0, 9)) for _ in range(7))
    return prefix + digits


def load_products(rng: random.Random, csv_path: Path) -> list[FakeProduct]:
    """Read the hand-written catalog and give each product a random stock level."""
    with csv_path.open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))
    return [
        FakeProduct(
            sku=row["sku"],
            name=row["name"],
            category=row["category"],
            price_jod=Decimal(row["price_jod"]),
            # 0 is allowed: a few products being out of stock is realistic.
            stock_qty=rng.randint(0, 60),
        )
        for row in rows
    ]


def make_order(
    rng: random.Random, customer: FakeCustomer, products: list[FakeProduct]
) -> FakeOrder:
    """Make one order for `customer`, with totals, status and payment that fit together."""
    created_at = pick_order_date(rng, customer)
    items = pick_items(rng, products)

    subtotal = sum(
        (line_total(item.quantity, item.unit_price_jod) for item in items), start=Decimal("0")
    )
    tax = sales_tax(subtotal)
    total = subtotal + tax

    return FakeOrder(
        customer_email=customer.email,
        status=pick_status(rng, age=REFERENCE_DATE - created_at),
        payment_method=pick_payment_method(rng, total),
        shipping_city=pick_shipping_city(rng, customer),
        created_at=created_at,
        items=items,
        subtotal_jod=subtotal,
        tax_jod=tax,
        total_jod=total,
    )


def pick_order_date(rng: random.Random, customer: FakeCustomer) -> datetime:
    """Pick when the order was placed: never before the customer joined."""
    if rng.random() < RECENT_ORDER_SHARE:
        window_start = REFERENCE_DATE - timedelta(days=7)
    else:
        window_start = REFERENCE_DATE - timedelta(days=365)
    return random_moment(rng, max(window_start, customer.created_at), REFERENCE_DATE)


def pick_shipping_city(rng: random.Random, customer: FakeCustomer) -> str:
    """Usually the customer's own city; sometimes a gift to family or work elsewhere."""
    if rng.random() < 0.9:
        return customer.city
    return pick_weighted(rng, CITY_WEIGHTS)


def pick_items(rng: random.Random, products: list[FakeProduct]) -> tuple[FakeOrderItem, ...]:
    """Pick 1-4 *different* products (the order_items primary key forbids repeats)."""
    item_count = rng.choices([1, 2, 3, 4], weights=[55, 30, 10, 5])[0]
    items = []
    for product in rng.sample(products, item_count):
        if product.category == "accessories":
            # Cheap things are often bought in twos and threes (cables, cases).
            quantity = rng.choices([1, 2, 3], weights=[70, 20, 10])[0]
        else:
            quantity = 1
        # The price is copied onto the item, like a real order does at checkout.
        items.append(FakeOrderItem(product.sku, quantity, product.price_jod))
    return tuple(items)


def pick_status(rng: random.Random, age: timedelta) -> str:
    """Pick a status that makes sense for how old the order is.

    A two-day-old order can't be 'delivered and returned'; a year-old one shouldn't
    still be 'pending'.
    """
    if age < timedelta(days=2):
        weights = {"pending": 50, "processing": 40, "cancelled": 10}
    elif age < timedelta(days=7):
        weights = {"processing": 20, "shipped": 60, "delivered": 15, "cancelled": 5}
    else:
        weights = {"delivered": 85, "cancelled": 8, "returned": 7}
    return pick_weighted(rng, weights)


def pick_payment_method(rng: random.Random, total: Decimal) -> str:
    """Pick how the order was paid. Installments only exist for bigger orders."""
    if total >= INSTALLMENTS_MIN_TOTAL_JOD:
        weights = {"cash_on_delivery": 40, "card": 40, "installments": 20}
    else:
        weights = {"cash_on_delivery": 50, "card": 50}
    return pick_weighted(rng, weights)


def pick_weighted(rng: random.Random, weights: dict[str, int]) -> str:
    """Pick one key of `weights`; a key with weight 40 is 4x as likely as one with 10."""
    return rng.choices(list(weights), weights=list(weights.values()))[0]


def random_moment(rng: random.Random, start: datetime, end: datetime) -> datetime:
    """Return a random point in time between `start` and `end`, to the second."""
    span_seconds = int((end - start).total_seconds())
    return start + timedelta(seconds=rng.randint(0, span_seconds))
