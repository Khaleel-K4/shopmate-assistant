"""Real extraction of one generated invoice with the real Gemini model.

Opt-in: uv run pytest -m llm   (1 model call; no database needed)
"""

import json
from pathlib import Path

import pytest

from shopmate.invoices.extraction import extract_invoice_from_pdf
from shopmate.invoices.schemas import Invoice
from shopmate.llm import get_chat_model

pytestmark = pytest.mark.llm

INVOICE_FOLDER = Path(__file__).resolve().parents[2] / "data" / "invoices"


def test_real_model_extracts_invoice_01_exactly() -> None:
    ground_truth = json.loads((INVOICE_FOLDER / "ground_truth.json").read_text(encoding="utf-8"))
    expected = Invoice.model_validate(ground_truth["invoices"][0]["invoice"])

    invoice = extract_invoice_from_pdf(
        (INVOICE_FOLDER / "invoice_01.pdf").read_bytes(), get_chat_model("main")
    )

    assert invoice == expected
