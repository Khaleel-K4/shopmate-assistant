"""Check that the numbers printed on an invoice agree with each other.

Returns a list of human-readable problems instead of raising (see `schemas.py` for
why). An empty list means the arithmetic is fine. The review step (3.4) turns any
problem into status `needs_review`.

Each check compares one printed number with the printed numbers it is built from,
never with our own recalculated chain. That way a single wrong number produces a
single, precise problem. Example: if only line 2 is wrong, we report line 2, and the
subtotal check still passes because the subtotal does match the printed line totals.
"""

from decimal import Decimal

from shopmate.invoices.schemas import Invoice, InvoiceLineItem
from shopmate.money import SALES_TAX_RATE, line_total, sales_tax

# How far apart two amounts may be and still count as equal: 10 fils (0.010 JOD).
# Suppliers round differently (per line vs. on the total), which can move a sum by a
# few fils. Anything above 10 fils is a real mistake, not rounding.
AMOUNT_TOLERANCE = Decimal("0.010")


def amounts_match(printed: Decimal, expected: Decimal) -> bool:
    """True if two amounts are equal within the rounding tolerance."""
    return abs(printed - expected) <= AMOUNT_TOLERANCE


def line_item_problem(number: int, item: InvoiceLineItem) -> str | None:
    """Check quantity x unit price = line total for one row (number is 1-based)."""
    expected = line_total(item.quantity, item.unit_price)
    if amounts_match(item.line_total, expected):
        return None
    return (
        f"Line {number} ({item.description}): {item.quantity} x {item.unit_price} "
        f"= {expected}, but the invoice says {item.line_total}"
    )


def arithmetic_problems(invoice: Invoice) -> list[str]:
    """Return every arithmetic mismatch on the invoice ([] if it all adds up).

    A check is skipped when a number it needs is missing: the missing-field review rule
    reports that, and we can't say a missing number is "wrong".
    """
    problems: list[str] = []

    for number, item in enumerate(invoice.line_items, start=1):
        problem = line_item_problem(number, item)
        if problem is not None:
            problems.append(problem)

    if invoice.subtotal is not None:
        lines_sum = sum((item.line_total for item in invoice.line_items), Decimal("0"))
        if not amounts_match(invoice.subtotal, lines_sum):
            problems.append(
                f"Subtotal: the line totals add up to {lines_sum}, "
                f"but the invoice says {invoice.subtotal}"
            )

    if invoice.subtotal is not None and invoice.tax is not None:
        expected_tax = sales_tax(invoice.subtotal)
        if not amounts_match(invoice.tax, expected_tax):
            problems.append(
                f"Tax: {SALES_TAX_RATE:.0%} of {invoice.subtotal} is {expected_tax}, "
                f"but the invoice says {invoice.tax}"
            )

    if invoice.subtotal is not None and invoice.tax is not None and invoice.total is not None:
        expected_total = invoice.subtotal + invoice.tax
        if not amounts_match(invoice.total, expected_total):
            problems.append(
                f"Total: {invoice.subtotal} + {invoice.tax} tax = {expected_total}, "
                f"but the invoice says {invoice.total}"
            )

    return problems
