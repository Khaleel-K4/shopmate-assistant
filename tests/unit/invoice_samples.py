"""A correct sample invoice shared by the invoice unit tests.

Each test starts from this valid invoice and breaks exactly one thing, so a failure
points at one rule.
"""

from typing import Any

from shopmate.invoices.schemas import Invoice


def valid_invoice_data() -> dict[str, Any]:
    """Raw data as an extractor would return it (strings for amounts, like JSON)."""
    return {
        "supplier_name": "Amman Electronics Trading Co.",
        "invoice_number": "INV-2026-0042",
        "invoice_date": "2026-11-03",
        "currency": "JOD",
        "line_items": [
            # 2 x 450.000 = 900.000
            {
                "description": 'Samsung 55" TV',
                "quantity": 2,
                "unit_price": "450.000",
                "line_total": "900.000",
            },
            # 5 x 3.750 = 18.750
            {
                "description": "HDMI cable 2m",
                "quantity": 5,
                "unit_price": "3.750",
                "line_total": "18.750",
            },
        ],
        "subtotal": "918.750",  # 900.000 + 18.750
        "tax": "147.000",  # 16% of 918.750
        "total": "1065.750",  # 918.750 + 147.000
    }


def make_invoice(**changes: Any) -> Invoice:
    """Build the valid sample invoice with some top-level fields replaced."""
    data = valid_invoice_data()
    data.update(changes)
    return Invoice.model_validate(data)
