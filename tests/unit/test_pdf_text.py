"""Unit tests for reading text out of invoice PDFs."""

from pathlib import Path

import pytest
from fpdf import FPDF

from shopmate.invoices import pdf_text
from shopmate.invoices.pdf_text import PdfTextError, extract_pdf_text

INVOICE_FOLDER = Path(__file__).resolve().parents[2] / "data" / "invoices"


def make_pdf(pages: int, text: str = "") -> bytes:
    """A small PDF with the given number of pages, each holding `text` (or nothing)."""
    pdf = FPDF()
    pdf.set_font("Helvetica", size=10)
    for _ in range(pages):
        pdf.add_page()
        if text:
            pdf.cell(text=text)
    return bytes(pdf.output())


def test_reads_the_text_of_a_real_invoice() -> None:
    text = extract_pdf_text((INVOICE_FOLDER / "invoice_01.pdf").read_bytes())

    assert "Al-Noor Electronics Trading Co." in text
    assert "INV-2026-0118" in text
    assert "2,046.472" in text


def test_joins_all_pages() -> None:
    text = extract_pdf_text(make_pdf(pages=2, text="Page text"))

    assert text.count("Page text") == 2


@pytest.mark.parametrize("not_a_pdf", [b"", b"hello", b"%PDF-1.7 broken"])
def test_non_pdf_bytes_are_rejected(not_a_pdf: bytes) -> None:
    with pytest.raises(PdfTextError):
        extract_pdf_text(not_a_pdf)


def test_pdf_without_text_is_rejected_as_a_probable_scan() -> None:
    with pytest.raises(PdfTextError, match="no text"):
        extract_pdf_text(make_pdf(pages=1))


def test_too_many_pages_is_rejected() -> None:
    with pytest.raises(PdfTextError, match="pages"):
        extract_pdf_text(make_pdf(pages=pdf_text.MAX_PAGES + 1, text="x"))


def test_too_much_text_is_rejected_not_cut(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pdf_text, "MAX_TEXT_CHARS", 10)

    with pytest.raises(PdfTextError, match="characters"):
        extract_pdf_text(make_pdf(pages=1, text="More than ten characters"))


def test_password_protected_pdf_is_rejected() -> None:
    pdf = FPDF()
    pdf.set_encryption(owner_password="owner", user_password="secret")
    pdf.add_page()
    pdf.set_font("Helvetica", size=10)
    pdf.cell(text="Locked")

    with pytest.raises(PdfTextError, match="password"):
        extract_pdf_text(bytes(pdf.output()))
