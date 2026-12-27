"""Review rules: decide whether an extracted invoice is `ok` or `needs_review`, and why.

The rules are pure functions. What they need from the database (known suppliers,
invoices already received) is passed in as a `ReviewContext`, which the save step
(3.5) builds from the database. So every rule is unit tested without a database.

Each reason has a `code` as well as a message: the accuracy eval (3.8) checks that a
bad invoice was flagged *for the right reason*, and the staff UI can group by code.

Design choice for supplier names: exact match after normalizing case, punctuation and
spaces, never "fuzzy" matching. Treating "Al-Nour" as the known "Al-Noor" would
wave through a look-alike supplier, which is a classic invoice fraud. A false alarm
costs staff one click; a missed fake supplier costs money.
"""

import re
from dataclasses import dataclass
from typing import Literal

from shopmate.invoices.arithmetic import arithmetic_problems
from shopmate.invoices.schemas import Invoice

ReasonCode = Literal["arithmetic", "missing_field", "duplicate_number", "unknown_supplier"]
ReviewStatus = Literal["ok", "needs_review"]
# (normalized supplier name, normalized invoice number): one invoice per supplier per number.
InvoiceKey = tuple[str, str]

# Fields an invoice must have to be booked, with the words used in the message.
REQUIRED_FIELDS = {
    "supplier_name": "supplier name",
    "invoice_number": "invoice number",
    "invoice_date": "invoice date",
    "subtotal": "subtotal",
    "tax": "tax amount",
    "total": "total",
}

NOT_LETTER_OR_DIGIT = re.compile(r"[\W_]+")


@dataclass(frozen=True)
class ReviewReason:
    code: ReasonCode
    message: str


@dataclass(frozen=True)
class ReviewResult:
    status: ReviewStatus
    reasons: tuple[ReviewReason, ...]


@dataclass(frozen=True)
class ReviewContext:
    """What the rules need to know beyond the invoice itself (comes from the DB)."""

    known_suppliers: frozenset[str]  # supplier names as stored; normalized when compared
    existing_invoice_keys: frozenset[InvoiceKey]  # see invoice_key()


def review_invoice(invoice: Invoice, context: ReviewContext) -> ReviewResult:
    """Run every rule. No reasons -> "ok", otherwise "needs_review" with all reasons."""
    reasons = [
        *missing_field_reasons(invoice),
        *unknown_supplier_reasons(invoice, context),
        *duplicate_number_reasons(invoice, context),
        *arithmetic_reasons(invoice),
    ]
    status: ReviewStatus = "needs_review" if reasons else "ok"
    return ReviewResult(status=status, reasons=tuple(reasons))


# --- The rules: each returns the reasons it found ([] if none) ---


def missing_field_reasons(invoice: Invoice) -> list[ReviewReason]:
    return [
        ReviewReason("missing_field", f"Missing {label}")
        for field, label in REQUIRED_FIELDS.items()
        if getattr(invoice, field) is None
    ]


def unknown_supplier_reasons(invoice: Invoice, context: ReviewContext) -> list[ReviewReason]:
    # A missing name is already reported by the missing-field rule.
    if invoice.supplier_name is None:
        return []
    known = {normalize_supplier_name(name) for name in context.known_suppliers}
    if normalize_supplier_name(invoice.supplier_name) in known:
        return []
    message = f"Supplier {invoice.supplier_name!r} is not in the list of known suppliers"
    return [ReviewReason("unknown_supplier", message)]


def duplicate_number_reasons(invoice: Invoice, context: ReviewContext) -> list[ReviewReason]:
    # Without both supplier and number there is no key to compare.
    if invoice.supplier_name is None or invoice.invoice_number is None:
        return []
    key = invoice_key(invoice.supplier_name, invoice.invoice_number)
    if key not in context.existing_invoice_keys:
        return []
    message = (
        f"Invoice number {invoice.invoice_number!r} from {invoice.supplier_name!r} "
        "was already received"
    )
    return [ReviewReason("duplicate_number", message)]


def arithmetic_reasons(invoice: Invoice) -> list[ReviewReason]:
    return [ReviewReason("arithmetic", problem) for problem in arithmetic_problems(invoice)]


# --- Normalizing names and numbers before comparing them ---


def normalize_supplier_name(name: str) -> str:
    """ "Al-Noor Electronics Trading Co." -> "al noor electronics trading co".

    Ignores case, punctuation and extra spaces, which the LLM or a clerk may change
    without changing the supplier. Letters themselves must match exactly.
    """
    words = NOT_LETTER_OR_DIGIT.sub(" ", name.casefold())
    return " ".join(words.split())


def normalize_invoice_number(number: str) -> str:
    """ " inv-2026-0118 " -> "INV-2026-0118". Case and spaces only.

    Dashes and slashes are kept: dropping them could make two different numbers
    ("12-3" and "1-23") look like the same one.
    """
    return " ".join(number.upper().split())


def invoice_key(supplier_name: str, invoice_number: str) -> InvoiceKey:
    """The identity of an invoice: the same number from the same supplier.

    The same number from two different suppliers is normal (each supplier counts
    on its own), so the key includes the supplier. The save step (3.5) stores this
    key, so "duplicate" means exactly the same thing here and in the database.
    """
    return (normalize_supplier_name(supplier_name), normalize_invoice_number(invoice_number))
