"""Exercise both staff interfaces without a network connection or a real token."""

from pathlib import Path
from unittest.mock import Mock

import pytest
from streamlit.testing.v1 import AppTest

from shopmate.staff_client import InvoiceUploadResult

UI = Path(__file__).resolve().parents[2] / "ui"


def staff_page(monkeypatch: pytest.MonkeyPatch) -> AppTest:
    monkeypatch.syspath_prepend(str(UI))
    app = AppTest.from_file(str(UI / "app.py"), default_timeout=10)
    app.session_state["token"] = "test"
    app.session_state["email"] = "staff@example.com"
    app.session_state["role"] = "staff"
    app.session_state["staff_page"] = "Supplier invoices"
    app.run()
    assert not app.exception
    return app


def test_local_staff_can_still_choose_a_pdf(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SHOPMATE_INVOICE_MODE", raising=False)
    app = staff_page(monkeypatch)
    assert len(app.get("file_uploader")) == 1
    assert any(button.label == "Extract and save" for button in app.button)


def test_public_staff_can_only_process_bundled_pdfs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SHOPMATE_INVOICE_MODE", "samples")
    app = staff_page(monkeypatch)
    assert not app.get("file_uploader")
    assert len(app.get("download_button")) == 3
    process = Mock(return_value=InvoiceUploadResult(1, "ok", [], False, {"line_items": []}))
    monkeypatch.setattr("staff_invoices.upload_invoice", process)
    for name in ("invoice_01.pdf", "invoice_09.pdf", "invoice_17.pdf"):
        app.button(key=f"process_{name}").click().run()
        assert not app.exception
        assert process.call_args.args[:2] == ((UI / "samples" / name).read_bytes(), name)
    assert process.call_count == 3
