"""Write the fake supplier invoices to data/invoices/ (30 PDFs + ground_truth.json).

Usage (from the repository root):
    uv run python scripts/generate_invoices.py

Same output on every run (fixed seed and creation date), so re-running only rewrites
the same files. Needs the dev dependencies (fpdf2), which `uv sync` installs.
"""

import json
from pathlib import Path

from shopmate.invoices.fake_invoices import generate_fake_invoices, to_ground_truth
from shopmate.invoices.pdf_writer import write_invoice_pdf

OUTPUT_FOLDER = Path(__file__).resolve().parents[1] / "data" / "invoices"
GROUND_TRUTH_FILE = "ground_truth.json"


def main() -> None:
    invoices = generate_fake_invoices()
    OUTPUT_FOLDER.mkdir(parents=True, exist_ok=True)

    for fake in invoices:
        write_invoice_pdf(fake, OUTPUT_FOLDER)

    ground_truth = to_ground_truth(invoices)
    text = json.dumps(ground_truth, indent=2, ensure_ascii=False) + "\n"
    (OUTPUT_FOLDER / GROUND_TRUTH_FILE).write_text(text, encoding="utf-8")

    print(f"Wrote {len(invoices)} PDFs and {GROUND_TRUTH_FILE} to {OUTPUT_FOLDER}")
    for fake in invoices:
        if fake.deliberate_error:
            print(f"  {fake.file_name}: deliberate error '{fake.deliberate_error}'")


if __name__ == "__main__":
    main()
