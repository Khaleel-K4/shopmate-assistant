"""Money rules for the store: Jordanian dinars, fils, and the 16% general sales tax.

One place for these rules, because the fake data generator (now) and invoice
validation (Phase 4) must round exactly the same way. Two modules rounding
differently would give totals that disagree by a fils.

Always Decimal, never float: Decimal("0.1") + Decimal("0.2") is exactly 0.3.
"""

from decimal import ROUND_HALF_UP, Decimal

# 1 JOD = 1000 fils, so amounts have 3 decimal places.
FILS = Decimal("0.001")

# Jordan's general sales tax rate.
SALES_TAX_RATE = Decimal("0.16")


def round_to_fils(amount: Decimal) -> Decimal:
    """Round to whole fils, halves going up (0.0005 -> 0.001), as people expect on a bill.

    Python's default would be "banker's rounding" (halves to the nearest even digit),
    which surprises anyone checking an invoice by hand.
    """
    return amount.quantize(FILS, rounding=ROUND_HALF_UP)


def sales_tax(subtotal: Decimal) -> Decimal:
    """Return the 16% sales tax on a subtotal, rounded to fils."""
    return round_to_fils(subtotal * SALES_TAX_RATE)


def line_total(quantity: int, unit_price: Decimal) -> Decimal:
    """Return quantity x unit price, rounded to fils."""
    return round_to_fils(quantity * unit_price)
