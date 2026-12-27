"""Read the text out of an invoice PDF (pypdf).

Only PDFs that contain real text are supported. A scanned invoice is a picture with
no text inside; reading it would need OCR, which is out of scope. Such files are
rejected with a clear message instead of being sent to the LLM as an empty string.

Limits (pages, characters) cap what one upload can make us send to the LLM. Over
the limit we refuse rather than cut the text: a cut would silently drop line items.
"""

import io

from pypdf import PdfReader

MAX_PAGES = 5
MAX_TEXT_CHARS = 20_000


class PdfTextError(Exception):
    """The file can't be used: not a PDF, locked, too long, or has no text."""


def extract_pdf_text(pdf_bytes: bytes) -> str:
    """Return all text of the PDF, pages joined by newlines."""
    reader = open_pdf(pdf_bytes)
    if reader.is_encrypted:
        raise PdfTextError("This PDF is password-protected")
    if len(reader.pages) > MAX_PAGES:
        raise PdfTextError(f"This PDF has {len(reader.pages)} pages; the limit is {MAX_PAGES}")

    try:
        page_texts = [page.extract_text() or "" for page in reader.pages]
    except Exception as error:
        raise PdfTextError("This PDF is damaged and its text can't be read") from error

    text = "\n".join(page_texts).strip()
    if not text:
        raise PdfTextError(
            "This PDF has no text (is it a scan?). Scanned invoices aren't supported"
        )
    if len(text) > MAX_TEXT_CHARS:
        raise PdfTextError(f"This PDF has more than {MAX_TEXT_CHARS} characters of text")
    return text


def open_pdf(pdf_bytes: bytes) -> PdfReader:
    """Parse the bytes as a PDF, or raise PdfTextError if they aren't one."""
    try:
        return PdfReader(io.BytesIO(pdf_bytes))
    except Exception as error:
        # pypdf raises several error types for broken files; to the caller they all
        # mean the same thing: this is not a usable PDF.
        raise PdfTextError("This file is not a readable PDF") from error
