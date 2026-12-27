"""One uploaded invoice PDF, from bytes to a saved, reviewed database row.

Steps, and why they are in this order:
1. Hash the file. If this exact file was saved before, return that invoice at once,
   without calling the LLM (no wasted free-tier quota, no second row).
2. Extract with the LLM, OUTSIDE any transaction. An LLM call can take 30 seconds;
   holding a database lock or an open transaction that long would block other work.
3. In one transaction: lock the invoices table, check the hash again (another upload
   may have finished meanwhile), read the review context, review, and save.

Why the table lock: without it, two copies of the same invoice uploaded at the same
moment could both see "no duplicate yet" and both be saved as `ok`. The lock makes
saves happen one after the other. Staff upload a handful of invoices a day, so the
cost is nil, and it is simpler to reason about than row-level tricks. Reading
invoices is not blocked by it (SHARE ROW EXCLUSIVE only conflicts with writes).
"""

import hashlib
from collections.abc import Callable
from dataclasses import dataclass

import psycopg

from shopmate.db.invoices import (
    SavedInvoice,
    find_invoice_by_file_hash,
    insert_invoice,
    load_invoice,
    load_review_context,
)
from shopmate.invoices.review import ReviewReason, ReviewStatus, review_invoice
from shopmate.invoices.schemas import Invoice

# Turns PDF bytes into an Invoice. In the app: extract_invoice_from_pdf with a real
# model. In tests: a fake that returns a fixed Invoice (and can fail if called).
Extractor = Callable[[bytes], Invoice]


@dataclass(frozen=True)
class UploadOutcome:
    invoice_id: int
    status: ReviewStatus
    reasons: tuple[ReviewReason, ...]
    invoice: Invoice  # the extracted values, as saved
    # True: this exact file was saved before; nothing new was extracted or stored.
    already_uploaded: bool


def file_sha256(pdf_bytes: bytes) -> str:
    """The file's SHA-256 as 64 hex characters: identical files, identical hash."""
    return hashlib.sha256(pdf_bytes).hexdigest()


def process_invoice_upload(
    conn: psycopg.Connection,
    pdf_bytes: bytes,
    file_name: str,
    uploaded_by: int,
    extract: Extractor,
) -> UploadOutcome:
    """Extract, review and save one uploaded invoice (or find it if already saved).

    `conn` must be in autocommit mode (get_connection(autocommit=True)). Otherwise
    the first SELECT would open a transaction that stays open during the slow LLM
    call. Errors from `extract` (PdfTextError, ExtractionError,
    ExtractionUnavailableError) are raised unchanged.
    """
    if not conn.autocommit:
        raise ValueError("process_invoice_upload needs an autocommit connection")

    digest = file_sha256(pdf_bytes)
    saved = find_invoice_by_file_hash(conn, digest)
    if saved is not None:
        return already_uploaded(conn, saved)

    invoice = extract(pdf_bytes)

    with conn.transaction():
        conn.execute("LOCK TABLE invoices IN SHARE ROW EXCLUSIVE MODE")
        saved = find_invoice_by_file_hash(conn, digest)
        if saved is not None:
            return already_uploaded(conn, saved)

        review = review_invoice(invoice, load_review_context(conn, invoice))
        invoice_id = insert_invoice(conn, invoice, review, file_name, digest, uploaded_by)

    return UploadOutcome(invoice_id, review.status, review.reasons, invoice, already_uploaded=False)


def already_uploaded(conn: psycopg.Connection, saved: SavedInvoice) -> UploadOutcome:
    """The outcome for a file saved before: its stored values and review, unchanged."""
    return UploadOutcome(
        saved.invoice_id,
        saved.status,
        saved.reasons,
        load_invoice(conn, saved.invoice_id),
        already_uploaded=True,
    )
