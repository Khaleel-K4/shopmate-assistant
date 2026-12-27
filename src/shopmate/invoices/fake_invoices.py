"""Generate fake supplier invoices (data only) for testing and evaluating extraction.

This module builds the invoices in memory and never draws a PDF (that's
pdf_writer.py), so the rules ("totals add up", "exactly three deliberate errors") are
unit tested in milliseconds.

Same seed -> exactly the same invoices, every time. The extraction eval (3.8) compares
the LLM's output with `ground_truth.json`, so the invoices must never drift.

Each supplier always uses the same layout and invoice-number format, like real
suppliers who print every invoice from one template. The three layouts differ on
purpose (column order, date format, labels, "JOD" vs "JD"): that is what makes the
extraction eval mean something.
"""

import random
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Literal

from shopmate.db.fake_data import DEFAULT_PRODUCTS_CSV, FakeProduct, load_products
from shopmate.invoices.schemas import Invoice, InvoiceLineItem
from shopmate.money import line_total, round_to_fils, sales_tax

DEFAULT_SEED = 42
INVOICE_COUNT = 30

Layout = Literal["classic", "modern", "local"]
DeliberateError = Literal["wrong_total", "wrong_line_math", "duplicate_number"]

# Invoices are dated in this window (before the fake data's reference date, 2026-11-01).
FIRST_INVOICE_DATE = date(2026, 1, 4)
LAST_INVOICE_DATE = date(2026, 10, 29)

# Which invoices (1-based position, oldest first) carry a deliberate error. Fixed
# positions instead of random ones, so anyone can open invoice_09.pdf and see the
# mistake. Positions 9, 17 and 25 land on three different layouts (see SUPPLIERS).
DELIBERATE_ERRORS: dict[int, DeliberateError] = {
    9: "wrong_total",
    17: "wrong_line_math",
    25: "duplicate_number",
}
# How much the "wrong_total" invoice overstates its total. Far above the 10-fils
# rounding tolerance, so it is clearly a mistake.
WRONG_TOTAL_EXTRA = Decimal("100.000")

MIN_LINES, MAX_LINES = 1, 10
MIN_QUANTITY, MAX_QUANTITY = 1, 12
# Suppliers sell to us below our shelf price: 70-85% of it.
MIN_COST_PERCENT, MAX_COST_PERCENT = 70, 85


@dataclass(frozen=True)
class Supplier:
    name: str
    address: str
    phone: str
    tax_number: str
    layout: Layout
    number_format: str  # str.format pattern with {n}, e.g. "INV-2026-{n:04d}"
    first_number: int


# Six made-up suppliers, two per layout. Listed so that layouts alternate
# (classic, modern, local, ...): invoice i goes to supplier i % 6.
SUPPLIERS: tuple[Supplier, ...] = (
    Supplier(
        name="Al-Noor Electronics Trading Co.",
        address="Wasfi Al-Tal Street 112, Amman, Jordan",
        phone="+962 6 551 2034",
        tax_number="10458823",
        layout="classic",
        number_format="INV-2026-{n:04d}",
        first_number=118,
    ),
    Supplier(
        name="Petra Digital Supplies",
        address="King Abdullah II Street 45, Irbid, Jordan",
        phone="+962 2 724 8810",
        tax_number="20973341",
        layout="modern",
        number_format="PDS/26/{n}",
        first_number=1187,
    ),
    Supplier(
        name="Zarqa Tech Wholesale",
        address="Industrial Zone, Block 7, Zarqa, Jordan",
        phone="+962 5 398 1157",
        tax_number="30612290",
        layout="local",
        number_format="{n}",
        first_number=55120,
    ),
    Supplier(
        name="Levant Gadget Distributors",
        address="Mecca Street 210, Amman, Jordan",
        phone="+962 6 582 4471",
        tax_number="11820476",
        layout="classic",
        number_format="LGD-{n:05d}",
        first_number=2210,
    ),
    Supplier(
        name="Dead Sea Computers LLC",
        address="Al-Madina Al-Munawara Street 77, Amman, Jordan",
        phone="+962 6 553 9020",
        tax_number="12094518",
        layout="modern",
        number_format="DSC-26-{n:03d}",
        first_number=41,
    ),
    Supplier(
        name="Aqaba Mobile & Accessories",
        address="Al-Hammamat Al-Tunisyya Street 9, Aqaba, Jordan",
        phone="+962 3 201 6645",
        tax_number="40337712",
        layout="local",
        number_format="AMA{n}",
        first_number=7730,
    ),
)


@dataclass(frozen=True)
class FakeInvoice:
    position: int  # 1-based, oldest first; also the file number
    supplier: Supplier
    invoice: Invoice  # the numbers exactly as printed (including any deliberate error)
    item_codes: tuple[str, ...]  # product SKUs, printed only by the "modern" layout
    deliberate_error: DeliberateError | None

    @property
    def file_name(self) -> str:
        return f"invoice_{self.position:02d}.pdf"


def generate_fake_invoices(seed: int = DEFAULT_SEED) -> list[FakeInvoice]:
    """Build all fake invoices, oldest first. Same seed -> equal invoices."""
    rng = random.Random(seed)
    products = load_products(rng, DEFAULT_PRODUCTS_CSV)
    dates = pick_invoice_dates(rng, INVOICE_COUNT)

    next_number = {supplier.name: supplier.first_number for supplier in SUPPLIERS}
    last_number: dict[str, str] = {}
    invoices: list[FakeInvoice] = []

    for index, invoice_date in enumerate(dates):
        position = index + 1
        supplier = SUPPLIERS[index % len(SUPPLIERS)]
        error = DELIBERATE_ERRORS.get(position)

        if error == "duplicate_number":
            # The supplier re-used the number of its previous invoice.
            number = last_number[supplier.name]
        else:
            number = supplier.number_format.format(n=next_number[supplier.name])
            # Real numbering has gaps (other customers get the numbers in between).
            next_number[supplier.name] += rng.randint(1, 40)
        last_number[supplier.name] = number

        chosen = rng.sample(products, rng.randint(MIN_LINES, MAX_LINES))
        lines = [make_line_item(rng, product) for product in chosen]
        if error == "wrong_line_math":
            lines = break_one_line(rng, lines)

        invoice = make_invoice(supplier, number, invoice_date, lines, error)
        invoices.append(
            FakeInvoice(
                position=position,
                supplier=supplier,
                invoice=invoice,
                item_codes=tuple(product.sku for product in chosen),
                deliberate_error=error,
            )
        )
    return invoices


def pick_invoice_dates(rng: random.Random, count: int) -> list[date]:
    """Random dates in the invoice window, oldest first (so numbers grow with time)."""
    window_days = (LAST_INVOICE_DATE - FIRST_INVOICE_DATE).days
    offsets = sorted(rng.randint(0, window_days) for _ in range(count))
    return [FIRST_INVOICE_DATE + timedelta(days=offset) for offset in offsets]


def make_line_item(rng: random.Random, product: FakeProduct) -> InvoiceLineItem:
    """One correct invoice row for a product at a wholesale price."""
    percent = rng.randint(MIN_COST_PERCENT, MAX_COST_PERCENT)
    unit_price = round_to_fils(product.price_jod * percent / 100)
    quantity = rng.randint(MIN_QUANTITY, MAX_QUANTITY)
    return InvoiceLineItem(
        description=product.name,
        quantity=quantity,
        unit_price=unit_price,
        line_total=line_total(quantity, unit_price),
    )


def break_one_line(rng: random.Random, lines: list[InvoiceLineItem]) -> list[InvoiceLineItem]:
    """Make one row's total wrong, as if the clerk typed quantity + 1.

    Only the row is wrong: the subtotal is later summed from the printed (wrong) row,
    so the line check is the one that has to catch it.
    """
    index = rng.randrange(len(lines))
    line = lines[index]
    wrong_total = line_total(line.quantity + 1, line.unit_price)
    broken = line.model_copy(update={"line_total": wrong_total})
    return [*lines[:index], broken, *lines[index + 1 :]]


def make_invoice(
    supplier: Supplier,
    number: str,
    invoice_date: date,
    lines: list[InvoiceLineItem],
    error: DeliberateError | None,
) -> Invoice:
    """Add up the printed rows into subtotal, tax and total (+ the wrong-total error)."""
    subtotal = sum((line.line_total for line in lines), Decimal("0"))
    tax = sales_tax(subtotal)
    total = subtotal + tax
    if error == "wrong_total":
        total += WRONG_TOTAL_EXTRA
    return Invoice(
        supplier_name=supplier.name,
        invoice_number=number,
        invoice_date=invoice_date,
        currency="JOD",
        line_items=lines,
        subtotal=subtotal,
        tax=tax,
        total=total,
    )


def to_ground_truth(invoices: list[FakeInvoice], seed: int = DEFAULT_SEED) -> dict[str, Any]:
    """The JSON the extraction eval compares against.

    Amounts are written as strings ("918.750"): a JSON number would be read back as a
    float and could lose the exact fils.
    """
    return {
        "seed": seed,
        "invoices": [
            {
                "file": fake.file_name,
                "layout": fake.supplier.layout,
                "deliberate_error": fake.deliberate_error,
                "invoice": fake.invoice.model_dump(mode="json"),
            }
            for fake in invoices
        ],
    }
