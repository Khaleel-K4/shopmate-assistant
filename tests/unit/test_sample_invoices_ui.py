"""The sample invoices offered for download (ui/sample_invoices.py, ui/samples/).

The samples are copies of generated PDFs in data/invoices/ (the Docker image only has
ui/, not data/). These tests make sure the copies never drift from the originals, that
what the page promises ("Should be flagged: ...") matches the mistake the generator put
in, and that nothing else sits in ui/samples/ (everything there ships in the image).
"""

import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

from shopmate.invoices.demo import SAMPLE_NAMES

REPO = Path(__file__).resolve().parents[2]
UI_FILE = REPO / "ui" / "sample_invoices.py"
INVOICE_FOLDER = REPO / "data" / "invoices"


def load_ui_module() -> ModuleType:
    """Load ui/sample_invoices.py by its path (ui/ isn't on the import path in tests)."""
    spec = importlib.util.spec_from_file_location("ui_sample_invoices", UI_FILE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up while being built
    spec.loader.exec_module(module)
    return module


ui = load_ui_module()


def test_demo_allowlist_matches_exactly_the_three_downloads() -> None:
    assert len(SAMPLE_NAMES) == 3
    downloads = {
        hashlib.sha256(s.path.read_bytes()).hexdigest(): s.file_name for s in ui.SAMPLE_INVOICES
    }
    assert downloads == SAMPLE_NAMES


def ground_truth_errors() -> dict[str, str | None]:
    """file name -> deliberate_error, from the committed ground_truth.json."""
    ground_truth = json.loads((INVOICE_FOLDER / "ground_truth.json").read_text(encoding="utf-8"))
    return {entry["file"]: entry["deliberate_error"] for entry in ground_truth["invoices"]}


def test_each_sample_is_an_exact_copy_of_its_generated_original() -> None:
    for sample in ui.SAMPLE_INVOICES:
        original = INVOICE_FOLDER / sample.file_name
        assert sample.path.read_bytes() == original.read_bytes(), sample.file_name


def test_each_sample_promises_the_mistake_the_generator_put_in() -> None:
    errors = ground_truth_errors()
    for sample in ui.SAMPLE_INVOICES:
        assert sample.deliberate_error == errors[sample.file_name], sample.file_name


def test_the_samples_folder_holds_only_the_listed_pdfs() -> None:
    listed = {sample.file_name for sample in ui.SAMPLE_INVOICES}
    on_disk = {path.name for path in ui.SAMPLE_FOLDER.iterdir()}
    assert on_disk == listed


def test_there_is_one_clean_sample_and_each_one_is_listed_once() -> None:
    names = [sample.file_name for sample in ui.SAMPLE_INVOICES]
    assert len(names) == len(set(names))
    assert [s.deliberate_error for s in ui.SAMPLE_INVOICES].count(None) == 1
