"""Sample invoice PDFs a visitor can download and then upload on the Supplier invoices page.

A recruiter trying the demo has no supplier invoice at hand, so the page offers three of
the generated fake invoices (scripts/generate_invoices.py): one clean, two with a
deliberate mistake the review rules should catch.

The PDFs are COPIES of data/invoices/ kept in ui/samples/, because the Docker image only
contains src/, ui/ and a few config files (.dockerignore is an allow-list). The unit test
tests/unit/test_sample_invoices_ui.py checks each copy is byte-identical to its original,
and that the "what to expect" here matches the original's deliberate_error in
ground_truth.json. test_invoice_pdfs.py already checks the originals against the generator.

No Streamlit import here: plain data, so the test can load this file on its own.
"""

from dataclasses import dataclass
from pathlib import Path

SAMPLE_FOLDER = Path(__file__).resolve().parent / "samples"


@dataclass(frozen=True)
class SampleInvoice:
    file_name: str
    label: str  # the download button's text
    expected: str  # what the upload should show, in one short sentence
    # The generator's name for the mistake built into this invoice (None = clean).
    deliberate_error: str | None

    @property
    def path(self) -> Path:
        return SAMPLE_FOLDER / self.file_name


SAMPLE_INVOICES = (
    SampleInvoice(
        file_name="invoice_01.pdf",
        label="Clean invoice",
        expected="Should come back OK.",
        deliberate_error=None,
    ),
    SampleInvoice(
        file_name="invoice_09.pdf",
        label="Wrong total",
        expected="Should be flagged: the total doesn't add up.",
        deliberate_error="wrong_total",
    ),
    SampleInvoice(
        file_name="invoice_17.pdf",
        label="Wrong line math",
        expected="Should be flagged: one line's quantity × price is off.",
        deliberate_error="wrong_line_math",
    ),
)
