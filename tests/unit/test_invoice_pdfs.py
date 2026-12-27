"""Unit tests for the invoice PDFs: they open, and their text matches the ground truth.

Text is read back with pypdf (the same library extraction will use), so these tests
also prove the PDFs have real, extractable text and aren't just pictures.
"""

import io
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from pypdf import PdfReader

from shopmate.invoices.fake_invoices import FakeInvoice, generate_fake_invoices, to_ground_truth
from shopmate.invoices.pdf_writer import format_amount, format_date, render_invoice_pdf

INVOICE_FOLDER = Path(__file__).resolve().parents[2] / "data" / "invoices"


def pdf_text(pdf_bytes: bytes) -> str:
    """All text of a one-page PDF, with whitespace squeezed (table cells can wrap)."""
    reader = PdfReader(io.BytesIO(pdf_bytes))
    assert len(reader.pages) == 1
    return squeeze(reader.pages[0].extract_text())


def squeeze(text: str) -> str:
    return " ".join(text.split())


def expected_strings(fake: FakeInvoice) -> list[str]:
    """Pieces of text the PDF must contain, formatted the way its layout prints them."""
    invoice = fake.invoice
    layout = fake.supplier.layout
    thousands = layout != "local"
    assert isinstance(invoice.invoice_date, date)
    assert isinstance(invoice.total, Decimal)
    strings = [
        str(invoice.supplier_name),
        str(invoice.invoice_number),
        format_date(invoice.invoice_date, layout),
        format_amount(invoice.total, thousands),
    ]
    for item in invoice.line_items:
        strings.append(item.description)
        strings.append(format_amount(item.line_total, thousands))
    return [squeeze(text) for text in strings]


def first_invoice_with_layout(layout: str) -> FakeInvoice:
    return next(f for f in generate_fake_invoices() if f.supplier.layout == layout)


@pytest.mark.parametrize("layout", ["classic", "modern", "local"])
def test_each_layout_renders_all_invoice_data(layout: str) -> None:
    fake = first_invoice_with_layout(layout)

    text = pdf_text(render_invoice_pdf(fake))

    for expected in expected_strings(fake):
        assert expected in text


def test_layouts_print_dates_differently() -> None:
    day = date(2026, 11, 3)

    assert format_date(day, "classic") == "2026-11-03"
    assert format_date(day, "modern") == "03 Nov 2026"
    assert format_date(day, "local") == "03/11/2026"


def test_amounts_always_show_three_decimals() -> None:
    assert format_amount(Decimal("1065.75")) == "1,065.750"
    assert format_amount(Decimal("1065.75"), thousands=False) == "1065.750"


def test_rendering_is_byte_identical_every_time() -> None:
    fake = generate_fake_invoices()[0]

    assert render_invoice_pdf(fake) == render_invoice_pdf(fake)


def test_longest_invoice_fits_on_one_page() -> None:
    longest = max(generate_fake_invoices(), key=lambda f: len(f.invoice.line_items))

    pdf_text(render_invoice_pdf(longest))  # asserts exactly one page


# --- The committed files in data/invoices/ ---


def test_committed_ground_truth_matches_the_generator() -> None:
    # Fails if someone changes the generator without re-running
    # scripts/generate_invoices.py (the eval would then test against stale answers).
    committed = json.loads((INVOICE_FOLDER / "ground_truth.json").read_text(encoding="utf-8"))

    assert committed == to_ground_truth(generate_fake_invoices())


def test_committed_pdfs_open_and_match_the_ground_truth() -> None:
    for fake in generate_fake_invoices():
        text = pdf_text((INVOICE_FOLDER / fake.file_name).read_bytes())
        for expected in expected_strings(fake):
            assert expected in text, f"{fake.file_name}: {expected!r} not found"
