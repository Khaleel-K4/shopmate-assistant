"""Integration tests: saving reviewed invoices in the real database.

Opt-in only: uv run pytest -m integration
Needs the migrated and seeded database (scripts/migrate.py, scripts/seed.py). Every
test runs in a transaction that is rolled back, so nothing is left behind.

The LLM is never called: `extract` is a fake that returns a known Invoice. Invoice
numbers get a random suffix, so the tests can't collide with invoices someone
uploaded through the app.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest

from shopmate.db.connection import get_connection
from shopmate.db.invoices import list_saved_invoices, load_invoice
from shopmate.invoices.fake_invoices import FakeInvoice, generate_fake_invoices
from shopmate.invoices.processing import Extractor, process_invoice_upload
from shopmate.invoices.schemas import Invoice

pytestmark = pytest.mark.integration

STAFF_EMAIL = "staff@example.com"


class Rollback(Exception):
    """Raised at the end of a transaction block to undo everything inside it."""


@contextmanager
def rolled_back(conn: psycopg.Connection) -> Iterator[None]:
    """Run the block in a transaction and always undo it."""
    try:
        with conn.transaction():
            yield
            raise Rollback
    except Rollback:
        pass


@pytest.fixture(scope="module")
def conn() -> Iterator[psycopg.Connection]:
    with get_connection(autocommit=True) as connection:
        yield connection


@pytest.fixture(scope="module")
def staff_id(conn: psycopg.Connection) -> int:
    row = conn.execute("SELECT id FROM users WHERE email = %s", (STAFF_EMAIL,)).fetchone()
    if row is None:
        pytest.fail(f"{STAFF_EMAIL} not found. Run: uv run python scripts/seed.py --reset")
    return row[0]


def fake_number(position: int) -> FakeInvoice:
    return generate_fake_invoices()[position - 1]


def with_unique_number(invoice: Invoice, number: str | None = None) -> Invoice:
    """A copy with a number no real upload has used."""
    return invoice.model_copy(update={"invoice_number": number or f"TEST-{uuid4().hex[:12]}"})


def returns(invoice: Invoice) -> Extractor:
    """A fake extractor that always 'reads' this invoice."""
    return lambda pdf_bytes: invoice


def must_not_extract(pdf_bytes: bytes) -> Invoice:
    raise AssertionError("The LLM extraction should not run for an already-saved file")


def unique_file() -> bytes:
    """Bytes no other upload has: the hash is what identifies a file."""
    return f"%PDF-test-{uuid4()}".encode()


def upload(conn: psycopg.Connection, staff_id: int, invoice: Invoice, pdf: bytes | None = None):
    return process_invoice_upload(
        conn, pdf or unique_file(), "test.pdf", staff_id, extract=returns(invoice)
    )


def test_saved_rows_match_the_invoice(conn: psycopg.Connection, staff_id: int) -> None:
    invoice = with_unique_number(fake_number(1).invoice)

    with rolled_back(conn):
        outcome = upload(conn, staff_id, invoice)
        header = conn.execute(
            """
            SELECT s.name, i.supplier_name, i.invoice_number, i.invoice_date, i.currency,
                   i.subtotal_jod, i.tax_jod, i.total_jod, i.status, i.review_reasons,
                   i.uploaded_by
            FROM invoices AS i LEFT JOIN suppliers AS s ON s.id = i.supplier_id
            WHERE i.id = %s
            """,
            (outcome.invoice_id,),
        ).fetchone()
        items = conn.execute(
            "SELECT line_number, description, quantity, unit_price_jod, line_total_jod"
            " FROM invoice_items WHERE invoice_id = %s ORDER BY line_number",
            (outcome.invoice_id,),
        ).fetchall()
        loaded = load_invoice(conn, outcome.invoice_id)

    assert outcome.status == "ok" and not outcome.already_uploaded
    assert outcome.invoice == invoice
    assert loaded == invoice  # reading it back gives exactly what was saved
    assert header == (
        "Al-Noor Electronics Trading Co.",  # linked to the known supplier row
        invoice.supplier_name,
        invoice.invoice_number,
        invoice.invoice_date,
        "JOD",
        invoice.subtotal,
        invoice.tax,
        invoice.total,
        "ok",
        [],
        staff_id,
    )
    assert items == [
        (number, item.description, item.quantity, item.unit_price, item.line_total)
        for number, item in enumerate(invoice.line_items, start=1)
    ]
    assert isinstance(items[0][3], Decimal)  # NUMERIC comes back exact, not as a float


def test_same_file_again_is_detected_without_calling_the_llm(
    conn: psycopg.Connection, staff_id: int
) -> None:
    pdf = unique_file()
    invoice = with_unique_number(fake_number(1).invoice)

    with rolled_back(conn):
        first = upload(conn, staff_id, invoice, pdf)
        second = process_invoice_upload(conn, pdf, "again.pdf", staff_id, must_not_extract)
        rows = conn.execute(
            "SELECT count(*) FROM invoices WHERE invoice_number = %s", (invoice.invoice_number,)
        ).fetchone()[0]

    assert second.already_uploaded
    assert second.invoice_id == first.invoice_id
    assert second.status == first.status
    assert second.invoice == invoice  # loaded from the database, not re-extracted
    assert rows == 1


def test_same_number_from_same_supplier_in_another_file_needs_review(
    conn: psycopg.Connection, staff_id: int
) -> None:
    number = f"TEST-{uuid4().hex[:12]}"
    original = with_unique_number(fake_number(19).invoice, number)
    # Invoice 25 is the generated duplicate: same supplier as 19, different content.
    resent = with_unique_number(fake_number(25).invoice, f" {number.lower()} ")

    with rolled_back(conn):
        first = upload(conn, staff_id, original)
        second = upload(conn, staff_id, resent)

    assert first.status == "ok"
    assert second.status == "needs_review"
    assert [reason.code for reason in second.reasons] == ["duplicate_number"]
    assert not second.already_uploaded


def test_unknown_supplier_is_saved_without_a_supplier_link(
    conn: psycopg.Connection, staff_id: int
) -> None:
    invoice = with_unique_number(fake_number(1).invoice).model_copy(
        update={"supplier_name": "Al-Nour Electronics Trading Co."}  # look-alike
    )

    with rolled_back(conn):
        outcome = upload(conn, staff_id, invoice)
        supplier_id = conn.execute(
            "SELECT supplier_id FROM invoices WHERE id = %s", (outcome.invoice_id,)
        ).fetchone()[0]

    assert outcome.status == "needs_review"
    assert [reason.code for reason in outcome.reasons] == ["unknown_supplier"]
    assert supplier_id is None


def test_wrong_total_is_stored_as_printed(conn: psycopg.Connection, staff_id: int) -> None:
    fake = fake_number(9)  # deliberate wrong_total
    invoice = with_unique_number(fake.invoice)

    with rolled_back(conn):
        outcome = upload(conn, staff_id, invoice)
        total, reasons = conn.execute(
            "SELECT total_jod, review_reasons FROM invoices WHERE id = %s",
            (outcome.invoice_id,),
        ).fetchone()

    assert total == fake.invoice.total  # not "fixed" by anyone
    assert outcome.status == "needs_review"
    assert reasons[0]["code"] == "arithmetic"
    assert reasons[0]["message"].startswith("Total:")


def test_status_and_reasons_must_agree(conn: psycopg.Connection, staff_id: int) -> None:
    with pytest.raises(psycopg.errors.CheckViolation), rolled_back(conn):
        conn.execute(
            """
            INSERT INTO invoices (currency, status, review_reasons, file_name,
                                  file_sha256, uploaded_by)
            VALUES ('JOD', 'ok', '[{"code": "arithmetic", "message": "x"}]', 'x.pdf',
                    repeat('a', 64), %s)
            """,
            (staff_id,),
        )


def test_loading_a_missing_invoice_raises(conn: psycopg.Connection) -> None:
    with pytest.raises(LookupError):
        load_invoice(conn, 999_999_999)


def test_saved_invoices_are_listed_newest_first_with_their_items(
    conn: psycopg.Connection, staff_id: int
) -> None:
    good = with_unique_number(fake_number(1).invoice)
    wrong_total = with_unique_number(fake_number(9).invoice)

    with rolled_back(conn):
        first = upload(conn, staff_id, good)
        second = upload(conn, staff_id, wrong_total)
        # Both were saved inside this transaction, so they are newer than any committed
        # invoice (same created_at: the id decides between them).
        newest = list_saved_invoices(conn, limit=2)
        only_one = list_saved_invoices(conn, limit=1)

    assert [entry.invoice_id for entry in newest] == [second.invoice_id, first.invoice_id]
    assert [entry.invoice_id for entry in only_one] == [second.invoice_id]

    flagged, ok = newest
    assert flagged.status == "needs_review"
    assert [reason.code for reason in flagged.reasons] == ["arithmetic"]
    assert flagged.invoice == wrong_total  # stored as printed, line items in order
    assert ok.status == "ok" and ok.reasons == ()
    assert ok.invoice == good
    assert ok.file_name == "test.pdf"
    assert ok.uploaded_at.tzinfo is not None  # TIMESTAMPTZ comes back with its zone


def test_demo_list_filters_before_limit_and_hides_original_names(
    conn: psycopg.Connection, staff_id: int
) -> None:
    sample = Path(__file__).resolve().parents[2] / "ui" / "samples" / "invoice_01.pdf"
    with rolled_back(conn):
        saved = upload(conn, staff_id, fake_number(1).invoice, sample.read_bytes())
        custom = upload(conn, staff_id, with_unique_number(fake_number(2).invoice))
        assert list_saved_invoices(conn, 1)[0].invoice_id == custom.invoice_id
        public = list_saved_invoices(conn, samples_only=True)
        assert saved.invoice_id in {entry.invoice_id for entry in public}
        assert custom.invoice_id not in {entry.invoice_id for entry in public}
        assert next(e for e in public if e.invoice_id == saved.invoice_id).file_name == sample.name
        assert list_saved_invoices(conn, 1, samples_only=True) == public[:1]


def test_known_suppliers_are_seeded(conn: psycopg.Connection) -> None:
    names = {row[0] for row in conn.execute("SELECT name FROM suppliers").fetchall()}

    assert {fake.supplier.name for fake in generate_fake_invoices()} <= names
