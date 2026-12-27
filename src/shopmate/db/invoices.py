"""Saving supplier invoices, looking up what the review rules need, and listing them.

The review rules themselves are pure (invoices/review.py). This module is the bridge:
it reads the facts they need from the database (`load_review_context`), writes the
reviewed invoice (`insert_invoice`), and reads saved invoices back for staff
(`load_invoice`, `list_saved_invoices`).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from shopmate.invoices.demo import SAMPLE_NAMES
from shopmate.invoices.review import (
    ReviewContext,
    ReviewReason,
    ReviewResult,
    ReviewStatus,
    invoice_key,
    normalize_invoice_number,
    normalize_supplier_name,
)
from shopmate.invoices.schemas import Invoice, InvoiceLineItem

# The staff list shows at most this many invoices, newest first. Enough for a demo
# store, and it keeps the response small; older invoices stay in the database.
MAX_LISTED_INVOICES = 50


@dataclass(frozen=True)
class SavedInvoice:
    """An invoice row's id and review outcome."""

    invoice_id: int
    status: ReviewStatus
    reasons: tuple[ReviewReason, ...]


@dataclass(frozen=True)
class InvoiceListEntry:
    """One saved invoice for the staff list: when and from which file, the review
    outcome, and the values as stored (header and line items)."""

    invoice_id: int
    uploaded_at: datetime
    file_name: str
    status: ReviewStatus
    reasons: tuple[ReviewReason, ...]
    invoice: Invoice


def find_invoice_by_file_hash(conn: psycopg.Connection, file_sha256: str) -> SavedInvoice | None:
    """The invoice saved from exactly this file, if any (file_sha256 is UNIQUE)."""
    row = conn.execute(
        "SELECT id, status, review_reasons FROM invoices WHERE file_sha256 = %s",
        (file_sha256,),
    ).fetchone()
    if row is None:
        return None
    invoice_id, status, reasons_json = row
    return SavedInvoice(invoice_id, status, reasons_from_json(reasons_json))


def reasons_from_json(reasons_json: list[dict[str, str]]) -> tuple[ReviewReason, ...]:
    """The review_reasons column ([{"code": ..., "message": ...}]) as ReviewReasons."""
    return tuple(ReviewReason(r["code"], r["message"]) for r in reasons_json)


def load_invoice(conn: psycopg.Connection, invoice_id: int) -> Invoice:
    """Read a saved invoice back, exactly as it was stored. LookupError if missing."""
    header = conn.execute(
        """
        SELECT supplier_name, invoice_number, invoice_date, currency,
               subtotal_jod, tax_jod, total_jod
        FROM invoices WHERE id = %s
        """,
        (invoice_id,),
    ).fetchone()
    if header is None:
        raise LookupError(f"No invoice with id {invoice_id}")
    items = conn.execute(
        "SELECT description, quantity, unit_price_jod, line_total_jod"
        " FROM invoice_items WHERE invoice_id = %s ORDER BY line_number",
        (invoice_id,),
    ).fetchall()

    return invoice_from_columns(header, [line_item_from_columns(*item) for item in items])


def list_saved_invoices(
    conn: psycopg.Connection, limit: int = MAX_LISTED_INVOICES, *, samples_only: bool = False
) -> list[InvoiceListEntry]:
    """The newest saved invoices (at most `limit`), each with its line items.

    Two queries instead of one per invoice: first the newest headers, then the line
    items of exactly those invoices. Ties on created_at (two saves in one transaction)
    are broken by id, so the order never changes between calls.
    """
    headers = conn.execute(
        """
        SELECT id, created_at, file_name, file_sha256, status, review_reasons,
               supplier_name, invoice_number, invoice_date, currency,
               subtotal_jod, tax_jod, total_jod
        FROM invoices
        WHERE NOT %s OR file_sha256 = ANY(%s)
        ORDER BY created_at DESC, id DESC
        LIMIT %s
        """,
        (samples_only, list(SAMPLE_NAMES), limit),
    ).fetchall()
    if not headers:
        return []

    invoice_ids = [row[0] for row in headers]
    item_rows = conn.execute(
        "SELECT invoice_id, description, quantity, unit_price_jod, line_total_jod"
        " FROM invoice_items WHERE invoice_id = ANY(%s) ORDER BY invoice_id, line_number",
        (invoice_ids,),
    ).fetchall()
    items_by_invoice: dict[int, list[InvoiceLineItem]] = {}
    for invoice_id, description, quantity, unit_price, line_total in item_rows:
        item = line_item_from_columns(description, quantity, unit_price, line_total)
        items_by_invoice.setdefault(invoice_id, []).append(item)

    entries = []
    for row in headers:
        invoice_id, uploaded_at, file_name, digest, status, reasons_json, *invoice_columns = row
        invoice = invoice_from_columns(invoice_columns, items_by_invoice.get(invoice_id, []))
        entries.append(
            InvoiceListEntry(
                invoice_id=invoice_id,
                uploaded_at=uploaded_at,
                file_name=SAMPLE_NAMES[digest] if samples_only else file_name,
                status=status,
                reasons=reasons_from_json(reasons_json),
                invoice=invoice,
            )
        )
    return entries


def invoice_from_columns(header: Sequence[Any], items: list[InvoiceLineItem]) -> Invoice:
    """An Invoice from the 7 header columns, in the order both queries above select them
    (supplier_name ... total_jod), plus its line items.

    Pydantic checks the values again; they passed the same checks before being saved.
    """
    supplier_name, number, invoice_date, currency, subtotal, tax, total = header
    return Invoice(
        supplier_name=supplier_name,
        invoice_number=number,
        invoice_date=invoice_date,
        currency=currency,
        line_items=items,
        subtotal=subtotal,
        tax=tax,
        total=total,
    )


def line_item_from_columns(
    description: str, quantity: int, unit_price: Any, line_total: Any
) -> InvoiceLineItem:
    """One invoice_items row (description, quantity, unit_price_jod, line_total_jod)."""
    return InvoiceLineItem(
        description=description, quantity=quantity, unit_price=unit_price, line_total=line_total
    )


def load_review_context(conn: psycopg.Connection, invoice: Invoice) -> ReviewContext:
    """Read what the review rules need: known suppliers, and whether this invoice's
    (supplier, number) was already saved.

    Only this invoice's own key is looked up, not every invoice ever saved.
    """
    names = frozenset(row[0] for row in conn.execute("SELECT name FROM suppliers").fetchall())

    existing: frozenset[tuple[str, str]] = frozenset()
    if invoice.supplier_name is not None and invoice.invoice_number is not None:
        key = invoice_key(invoice.supplier_name, invoice.invoice_number)
        found = conn.execute(
            "SELECT 1 FROM invoices WHERE supplier_key = %s AND number_key = %s LIMIT 1", key
        ).fetchone()
        if found is not None:
            existing = frozenset({key})

    return ReviewContext(known_suppliers=names, existing_invoice_keys=existing)


def find_supplier_id(conn: psycopg.Connection, supplier_name: str | None) -> int | None:
    """The id of a known supplier, matched the same way as the review rule does."""
    if supplier_name is None:
        return None
    row = conn.execute(
        "SELECT id FROM suppliers WHERE name_key = %s", (normalize_supplier_name(supplier_name),)
    ).fetchone()
    return None if row is None else row[0]


def insert_invoice(
    conn: psycopg.Connection,
    invoice: Invoice,
    review: ReviewResult,
    file_name: str,
    file_sha256: str,
    uploaded_by: int,
) -> int:
    """Save the invoice header and its line items. Returns the new invoice id.

    Every value is stored as printed, wrong numbers included (see 004_invoices.sql).
    Call it inside a transaction so the header and items are saved together.
    """
    supplier_key = normalize_supplier_name(invoice.supplier_name) if invoice.supplier_name else None
    number_key = (
        normalize_invoice_number(invoice.invoice_number) if invoice.invoice_number else None
    )
    row = conn.execute(
        """
        INSERT INTO invoices (
            supplier_id, supplier_name, invoice_number, invoice_date, currency,
            subtotal_jod, tax_jod, total_jod, supplier_key, number_key,
            status, review_reasons, file_name, file_sha256, uploaded_by
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING id
        """,
        (
            find_supplier_id(conn, invoice.supplier_name),
            invoice.supplier_name,
            invoice.invoice_number,
            invoice.invoice_date,
            invoice.currency,
            invoice.subtotal,
            invoice.tax,
            invoice.total,
            supplier_key,
            number_key,
            review.status,
            Jsonb(review_reasons_json(review)),
            file_name,
            file_sha256,
            uploaded_by,
        ),
    ).fetchone()
    invoice_id: int = row[0]

    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO invoice_items (invoice_id, line_number, description, quantity,"
            " unit_price_jod, line_total_jod) VALUES (%s, %s, %s, %s, %s, %s)",
            invoice_item_rows(invoice_id, invoice),
        )
    return invoice_id


def review_reasons_json(review: ReviewResult) -> list[dict[str, str]]:
    """The reasons as plain JSON objects for the review_reasons column."""
    return [{"code": reason.code, "message": reason.message} for reason in review.reasons]


def invoice_item_rows(invoice_id: int, invoice: Invoice) -> list[tuple[Any, ...]]:
    """One row per line item, numbered from 1 in printed order."""
    return [
        (invoice_id, number, item.description, item.quantity, item.unit_price, item.line_total)
        for number, item in enumerate(invoice.line_items, start=1)
    ]
