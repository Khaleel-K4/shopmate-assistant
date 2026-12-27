"""Pydantic models for a supplier invoice: what the LLM read from the PDF.

These models check the *shape* of the data (types, signs, decimals), not whether the
numbers add up. That is deliberate:

* A supplier invoice with a wrong total is a real document we must keep and show to
  staff as `needs_review`. If Pydantic rejected it, we would lose it entirely.
* In extraction, validation errors are usually sent back to the LLM to retry. A model
  told "the total doesn't add up" could quietly "fix" the total, hiding exactly the
  invoice we want to catch.

So the arithmetic lives in `invoices/arithmetic.py` and returns a list of problems
instead of raising.

Header fields can be `None`: a missing invoice number is a fact about the document
(the review step turns it into a reason), not a crash. Types are never relaxed: if a
date is present, it must be a real date.
"""

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, Field, StringConstraints


def blank_to_none(value: object) -> object:
    """Treat an empty or whitespace-only string as "not on the invoice".

    LLMs often answer "" instead of null for a field they couldn't find. Without this,
    "" would count as a supplier name and the missing-field review rule would miss it.
    """
    if isinstance(value, str) and not value.strip():
        return None
    return value


# Matches the database's NUMERIC(10,3): up to 9,999,999.999 JOD, at most 3 decimals
# (1 JOD = 1000 fils). A 4th decimal means the LLM misread the number, so we reject it
# instead of silently rounding it away.
Money = Annotated[Decimal, Field(ge=0, max_digits=10, decimal_places=3)]
PositiveMoney = Annotated[Decimal, Field(gt=0, max_digits=10, decimal_places=3)]

# Text read from the invoice. Length caps are guards against a runaway extraction,
# not business rules.
SupplierName = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
InvoiceNumber = Annotated[str, StringConstraints(strip_whitespace=True, max_length=50)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]


class InvoiceLineItem(BaseModel):
    """One row of the invoice table, exactly as printed (not recalculated)."""

    description: Description
    quantity: int = Field(gt=0)  # whole units: we buy electronics, not kilograms
    unit_price: PositiveMoney
    line_total: Money


class Invoice(BaseModel):
    """A supplier invoice as extracted from its PDF.

    Every amount is the number printed on the invoice. Whether those numbers agree with
    each other is checked separately by `arithmetic_problems()`.
    """

    supplier_name: Annotated[SupplierName | None, BeforeValidator(blank_to_none)] = None
    invoice_number: Annotated[InvoiceNumber | None, BeforeValidator(blank_to_none)] = None
    invoice_date: Annotated[date | None, BeforeValidator(blank_to_none)] = None
    # The store only buys in Jordanian dinars. Another currency means either a misread
    # or an invoice we can't book, so it fails validation.
    currency: Literal["JOD"]
    # At least one row: an invoice with no items means extraction failed.
    line_items: list[InvoiceLineItem] = Field(min_length=1)
    subtotal: Money | None = None
    tax: Money | None = None  # 16% general sales tax
    total: Money | None = None
