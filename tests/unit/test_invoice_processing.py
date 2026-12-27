"""Unit tests for the parts of invoice saving that need no database."""

from decimal import Decimal

import pytest
from invoice_samples import make_invoice

from shopmate.db.invoices import invoice_item_rows, review_reasons_json
from shopmate.invoices.processing import file_sha256, process_invoice_upload
from shopmate.invoices.review import ReviewReason, ReviewResult


def test_identical_files_have_identical_hashes() -> None:
    assert file_sha256(b"%PDF-1.4 same") == file_sha256(b"%PDF-1.4 same")
    assert file_sha256(b"%PDF-1.4 same") != file_sha256(b"%PDF-1.4 other")


def test_hash_is_64_lowercase_hex_characters() -> None:
    digest = file_sha256(b"anything")

    assert len(digest) == 64
    assert set(digest) <= set("0123456789abcdef")


def test_line_items_become_numbered_rows_in_printed_order() -> None:
    rows = invoice_item_rows(7, make_invoice())

    assert rows == [
        (7, 1, 'Samsung 55" TV', 2, Decimal("450.000"), Decimal("900.000")),
        (7, 2, "HDMI cable 2m", 5, Decimal("3.750"), Decimal("18.750")),
    ]


def test_review_reasons_become_plain_json_objects() -> None:
    review = ReviewResult(
        status="needs_review",
        reasons=(ReviewReason("missing_field", "Missing tax amount"),),
    )

    assert review_reasons_json(review) == [
        {"code": "missing_field", "message": "Missing tax amount"}
    ]


def test_ok_review_has_no_reasons() -> None:
    assert review_reasons_json(ReviewResult(status="ok", reasons=())) == []


class NotAutocommitConnection:
    autocommit = False


def test_upload_refuses_a_connection_that_would_hold_a_transaction_open() -> None:
    def extract_must_not_run(pdf_bytes: bytes) -> None:
        raise AssertionError("extraction should not start")

    with pytest.raises(ValueError, match="autocommit"):
        process_invoice_upload(
            NotAutocommitConnection(),  # type: ignore[arg-type]
            b"%PDF",
            "invoice.pdf",
            uploaded_by=1,
            extract=extract_must_not_run,  # type: ignore[arg-type]
        )
