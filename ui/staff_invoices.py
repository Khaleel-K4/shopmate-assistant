"""Staff page "Supplier invoices": process PDFs and browse recent saved invoices.

Shown by ui/app.py to logged-in staff. It only talks to the API (staff_client.py).

Two tabs:
- Upload (local) or Samples (public): only local users see a custom PDF picker.
- Saved invoices (step 6.6): recent permitted invoices from the database, newest first, so an
  invoice uploaded in an earlier visit can still be found. Click a row to see its line
  items. The list is loaded once when the tab is opened and kept in session_state;
  "Refresh" and every new upload load it again.

Untrusted text: the supplier name, item names, the review messages that quote them and
the file name were written by an outside company or the uploader. They are shown only
with st.text and st.dataframe (plain text), never through markdown, so a crafted invoice
can't put links or images on this page. Fixed sentences written here may use st.info,
st.success and st.warning.
"""

from collections.abc import Callable
from typing import Any

import streamlit as st

# ui/sample_invoices.py, ui/style.py and ui/visitor.py (Streamlit puts this folder on sys.path).
from sample_invoices import SAMPLE_INVOICES, SampleInvoice
from style import empty_state, page_header
from visitor import current_visitor_ip

from shopmate.chat_client import BackendError, SessionExpiredError
from shopmate.config import sample_invoices_only
from shopmate.staff_client import (
    MISSING_VALUE,
    InvoiceUploadResult,
    SavedInvoice,
    list_saved_invoices,
    saved_invoice_rows,
    upload_invoice,
)

# Friendly names for the review rules' reason codes (invoices/review.py).
REASON_LABELS = {
    "arithmetic": "Numbers don't add up",
    "missing_field": "Missing field",
    "duplicate_number": "Duplicate invoice number",
    "unknown_supplier": "Unknown supplier",
}

HEADER_FIELDS = [
    ("supplier_name", "Supplier"),
    ("invoice_number", "Invoice number"),
    ("invoice_date", "Date"),
    ("currency", "Currency"),
    ("subtotal", "Subtotal"),
    ("tax", "Sales tax (16%)"),
    ("total", "Total"),
]

UPLOAD_TAB = "📤 Upload"
SAVED_TAB = "🗂️ Saved invoices"
# The saved-invoice table's widget key: its row selection lives under this name.
SAVED_TABLE_KEY = "saved_invoices_table"


def show_invoices_page(api_url: str, log_out: Callable[[str | None], None]) -> None:
    """The page: header and the two tabs (the sidebar is in app.py)."""
    page_header(
        "🧾",
        "Supplier invoices",
        "The AI reads the PDF, the review rules check it, and it is saved.",
    )

    # on_change="rerun" makes the tabs remember which one is open (.open), so the saved
    # list is only fetched when its tab is actually shown.
    samples_only = sample_invoices_only()
    if samples_only:
        st.info(
            "This public demo uses three fictional invoices. Everyone using the staff demo "
            "can see their saved results. Personal PDFs cannot be uploaded."
        )
    first_tab = "📄 Samples" if samples_only else UPLOAD_TAB
    upload_tab, saved_tab = st.tabs([first_tab, SAVED_TAB], key="invoice_tab", on_change="rerun")
    if upload_tab.open:
        with upload_tab:
            show_upload_tab(api_url, log_out, samples_only)
    if saved_tab.open:
        with saved_tab:
            show_saved_tab(api_url, log_out, first_tab)


# --- Upload tab ------------------------------------------------------------------------


def show_upload_tab(
    api_url: str, log_out: Callable[[str | None], None], samples_only: bool
) -> None:
    """The upload form and this login's results, newest first."""
    st.caption("Invoices that need a person to look at them are marked Needs review.")
    selected = show_sample_downloads(samples_only)
    if samples_only:
        if selected is not None:
            handle_upload(selected.path.read_bytes(), selected.file_name, api_url, log_out)
    else:
        with st.form("invoice_upload", clear_on_submit=True):
            pdf = st.file_uploader("Invoice PDF", type=["pdf"])
            submitted = st.form_submit_button("Extract and save", type="primary", icon="✨")
        if submitted:
            if pdf is None:
                st.warning("Choose a PDF file first.")
            else:
                handle_upload(pdf.getvalue(), pdf.name, api_url, log_out)

    if not samples_only and not st.session_state.uploads:
        empty_state(
            "📄",
            "Drop in a supplier invoice",
            (
                "Choose a PDF (at most 5 MB), or a sample from above, and press Extract "
                "and save. Totals that "
                "don't add up, unknown suppliers and duplicates get flagged.",
                "Everything you upload is also listed in the Saved invoices tab.",
            ),
        )
    for upload in st.session_state.uploads:
        show_upload(upload["file_name"], upload["result"])


def show_sample_downloads(samples_only: bool) -> SampleInvoice | None:
    """Download buttons for the sample invoices, for visitors without a PDF of their own.

    The files are fixed PDFs from this repository (ui/samples/), not user data.
    on_click="ignore": a download doesn't rerun the page, so the results stay on screen.
    """
    selected = None
    with st.container(border=True):
        st.caption(
            "Choose a sample to process, or download its PDF to check the numbers. "
            "Previously processed samples show their saved results."
            if samples_only
            else "Download a fictional sample and upload it below. Previously uploaded "
            "samples show their saved results."
        )
        columns = st.columns(len(SAMPLE_INVOICES))
        for column, sample in zip(columns, SAMPLE_INVOICES, strict=True):
            with column:
                if samples_only and st.button(
                    sample.label, key=f"process_{sample.file_name}", type="primary", width="stretch"
                ):
                    selected = sample
                st.download_button(
                    f"Download {sample.file_name}" if samples_only else sample.label,
                    data=sample.path.read_bytes(),
                    file_name=sample.file_name,
                    mime="application/pdf",
                    key=f"sample_{sample.file_name}",
                    on_click="ignore",
                    icon="📥",
                    width="stretch",
                )
                st.caption(sample.expected)
    return selected


def handle_upload(
    data: bytes, file_name: str, api_url: str, log_out: Callable[[str | None], None]
) -> None:
    """Send the chosen file to the API and keep the result (newest first)."""
    try:
        with st.spinner("Reading the invoice... this can take up to a minute."):
            result = upload_invoice(
                data,
                file_name,
                st.session_state.token,
                api_url,
                visitor_ip=current_visitor_ip(),
            )
    except SessionExpiredError as error:
        log_out(str(error))
        st.rerun()
    except BackendError as error:
        st.error(f"The file was not saved. {error}")
    else:
        st.session_state.uploads.insert(0, {"file_name": file_name, "result": result})
        # The saved list is now out of date: load it again when its tab is opened.
        forget_saved_invoices()


def show_upload(file_name: str, result: InvoiceUploadResult) -> None:
    """One result card: status (highlighted when it needs review), reasons, data."""
    needs_review = result.status == "needs_review"
    with st.container(border=True):
        st.text(file_name)
        if needs_review:
            count = len(result.reasons)
            st.warning(
                f"Needs review: saved as invoice #{result.invoice_id}, "
                f"but {count} check{'s' if count != 1 else ''} failed.",
                icon="⚠️",
            )
            show_reasons(result.reasons)
        else:
            st.success(f"OK: saved as invoice #{result.invoice_id}. All checks passed.", icon="✅")

        if result.already_uploaded:
            st.info(
                "This exact file was uploaded before, so nothing was read or saved again. "
                "Showing the saved invoice."
            )

        with st.expander("Extracted data", expanded=needs_review):
            show_invoice_tables(result.invoice)


# --- Saved invoices tab ----------------------------------------------------------------


def forget_saved_invoices() -> None:
    """Drop the loaded list (and the table's row selection), so it is loaded again.

    The selection is a row NUMBER: in a reloaded list, row 0 may be a different
    invoice, so it is cleared too. Also used as the Refresh button's callback.
    """
    st.session_state.saved_invoices = None
    st.session_state.pop(SAVED_TABLE_KEY, None)


def show_saved_tab(api_url: str, log_out: Callable[[str | None], None], first_tab: str) -> None:
    """Recent invoices allowed in this mode and the selected row's details."""
    st.button("Refresh", icon="🔄", key="refresh_saved", on_click=forget_saved_invoices)
    if st.session_state.saved_invoices is None:
        load_saved_invoices(api_url, log_out)
    saved_list = st.session_state.saved_invoices
    if saved_list is None:
        return  # loading failed; the error is already on the page

    invoices = saved_list.invoices
    if not invoices:
        empty_state(
            "🗂️",
            "No invoices saved yet",
            (f"Process an invoice in the {first_tab} tab to see it here.",),
        )
        return

    show_saved_counts(invoices)
    event = st.dataframe(
        saved_invoice_rows(invoices),
        key=SAVED_TABLE_KEY,
        on_select="rerun",
        selection_mode="single-row",
        hide_index=True,
        width="stretch",
    )
    if len(invoices) >= saved_list.limit:
        st.caption(f"Showing the newest {saved_list.limit} invoices.")

    selected_rows = event.selection.rows
    if not selected_rows or selected_rows[0] >= len(invoices):
        st.caption("👆 Click a row to see that invoice's line items and review notes.")
        return
    show_saved_invoice(invoices[selected_rows[0]])


def load_saved_invoices(api_url: str, log_out: Callable[[str | None], None]) -> None:
    """Fetch the list from the API into session_state (or show why it failed)."""
    try:
        with st.spinner("Loading the saved invoices..."):
            st.session_state.saved_invoices = list_saved_invoices(
                st.session_state.token, api_url, visitor_ip=current_visitor_ip()
            )
    except SessionExpiredError as error:
        log_out(str(error))
        st.rerun()
    except BackendError as error:
        # "Too many requests..." (429) or "can't be loaded right now" (503). Refresh tries
        # again; nothing is fetched by itself in the meantime.
        st.error(str(error))


def show_saved_counts(invoices: list[SavedInvoice]) -> None:
    """Three numbers above the table: listed, OK, needs review."""
    needs_review = sum(1 for saved in invoices if saved.status == "needs_review")
    listed, ok, review = st.columns(3)
    listed.metric("🗂️ Listed", len(invoices))
    ok.metric("✅ OK", len(invoices) - needs_review)
    review.metric("⚠️ Needs review", needs_review)


def show_saved_invoice(saved: SavedInvoice) -> None:
    """One saved invoice: status, reasons, header fields and line items."""
    with st.container(border=True):
        st.subheader(f"Invoice #{saved.invoice_id}")
        st.text(saved.file_name)  # chosen by the uploader: plain text
        if saved.status == "needs_review":
            count = len(saved.reasons)
            st.warning(f"Needs review: {count} check{'s' if count != 1 else ''} failed.", icon="⚠️")
            show_reasons(saved.reasons)
        else:
            st.success("OK: all checks passed.", icon="✅")
        show_invoice_tables(saved.invoice)


# --- Shared by both tabs -----------------------------------------------------------------


def show_reasons(reasons: list[dict[str, str]]) -> None:
    """The review reasons, one per line. st.text: plain text that wraps (no markdown)."""
    for line in reason_lines(reasons):
        st.text(line)


def show_invoice_tables(invoice: dict[str, Any]) -> None:
    """The header fields, then the line items."""
    st.dataframe(header_rows(invoice), hide_index=True, width="stretch")
    st.dataframe(line_item_rows(invoice), hide_index=True, width="stretch")


def reason_lines(reasons: list[dict[str, str]]) -> list[str]:
    """ "• Numbers don't add up: Total: 5153.810 + 824.610 tax = ..." per reason."""
    return [f"• {REASON_LABELS.get(r['code'], r['code'])}: {r['message']}" for r in reasons]


def header_rows(invoice: dict[str, Any]) -> list[dict[str, str]]:
    """Field / value pairs. Amounts stay strings ("1065.750"): no float rounding."""
    return [
        {
            "Field": label,
            "Value": MISSING_VALUE if invoice.get(key) is None else str(invoice[key]),
        }
        for key, label in HEADER_FIELDS
    ]


def line_item_rows(invoice: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "#": number,
            "Description": item["description"],
            "Qty": item["quantity"],
            "Unit price (JOD)": item["unit_price"],
            "Line total (JOD)": item["line_total"],
        }
        for number, item in enumerate(invoice["line_items"], start=1)
    ]
