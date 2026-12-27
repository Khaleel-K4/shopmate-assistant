"""Draw a fake supplier invoice as a PDF, in one of three layouts.

Needs `fpdf2`, which is a *dev* dependency: only scripts/generate_invoices.py and the
tests import this module. The running app reads invoice PDFs but never creates them.

The layouts differ the way real suppliers' invoices differ: column order, date
format ("2026-11-03" / "03 Nov 2026" / "03/11/2026"), labels ("Total" / "Amount due" /
"Grand total") and currency ("JOD" / "JD"). Extraction has to cope with all of them.

Only built-in PDF fonts (Helvetica), so no font files to ship. They can't draw Arabic,
which is fine: the invoices are in English, as most B2B invoices in Jordan are.
"""

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

from fpdf import FPDF
from fpdf.enums import XPos, YPos
from fpdf.fonts import FontFace

from shopmate.invoices.fake_invoices import FakeInvoice, Supplier
from shopmate.invoices.schemas import Invoice

# A fixed creation date makes every run write byte-identical PDFs, so regenerating
# them doesn't show up as a change in git.
FIXED_CREATION_DATE = datetime(2026, 11, 1, tzinfo=UTC)

BILL_TO = ("ShopMate Electronics", "Abdali Boulevard, Amman, Jordan")

PAGE_WIDTH_MM = 180  # A4 (210 mm) minus 15 mm margins on each side
LINE_HEIGHT_MM = 6


# --- Formatting: the tests use these too, so test and PDF always agree. ---


def format_amount(amount: Decimal, thousands: bool = True) -> str:
    """1065.75 -> "1,065.750" (or "1065.750"). Always 3 decimals: JOD has 1000 fils."""
    if thousands:
        return f"{amount:,.3f}"
    return f"{amount:.3f}"


def format_date(invoice_date: date, layout: str) -> str:
    """Each layout prints dates its own way."""
    if layout == "classic":
        return invoice_date.isoformat()  # 2026-11-03
    if layout == "modern":
        return invoice_date.strftime("%d %b %Y")  # 03 Nov 2026
    return invoice_date.strftime("%d/%m/%Y")  # 03/11/2026 (day first, as in Jordan)


# --- Public entry points ---


def render_invoice_pdf(fake: FakeInvoice) -> bytes:
    """Draw one invoice in its supplier's layout and return the PDF file's bytes."""
    pdf = new_page()
    layout = fake.supplier.layout
    if layout == "classic":
        draw_classic(pdf, fake.supplier, fake.invoice)
    elif layout == "modern":
        draw_modern(pdf, fake.supplier, fake.invoice, fake.item_codes)
    else:
        draw_local(pdf, fake.supplier, fake.invoice)
    return bytes(pdf.output())


def write_invoice_pdf(fake: FakeInvoice, folder: Path) -> Path:
    """Write the invoice to folder/<file_name> and return the path."""
    path = folder / fake.file_name
    path.write_bytes(render_invoice_pdf(fake))
    return path


# --- The three layouts ---


def draw_classic(pdf: FPDF, supplier: Supplier, invoice: Invoice) -> None:
    """Supplier top-left, invoice details top-right, "Amount" column, ISO dates, JOD."""
    top = pdf.get_y()
    text_block(pdf, x=15, y=top, width=110, lines=supplier_lines(supplier), bold_first=True)
    details = [
        "INVOICE",
        f"Invoice No: {invoice.invoice_number}",
        f"Date: {format_date(require(invoice.invoice_date), 'classic')}",
        f"Currency: {invoice.currency}",
    ]
    text_block(pdf, x=125, y=top, width=70, lines=details, bold_first=True, align="R")
    pdf.ln(4)
    bill_to(pdf)

    header = ("Description", "Qty", "Unit Price", "Amount")
    rows = [
        (
            item.description,
            str(item.quantity),
            format_amount(item.unit_price),
            format_amount(item.line_total),
        )
        for item in invoice.line_items
    ]
    item_table(pdf, header, rows, col_widths=(95, 20, 32, 33))

    totals(
        pdf,
        [
            ("Subtotal", format_amount(require(invoice.subtotal))),
            ("Sales Tax (16%)", format_amount(require(invoice.tax))),
            ("Total (JOD)", format_amount(require(invoice.total))),
        ],
    )
    footer_note(pdf, "Payment due within 30 days. Thank you for your business.")


def draw_modern(
    pdf: FPDF, supplier: Supplier, invoice: Invoice, item_codes: tuple[str, ...]
) -> None:
    """Name banner, "Inv #", "03 Nov 2026" dates, item codes, price before quantity."""
    pdf.set_fill_color(30, 60, 110)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(PAGE_WIDTH_MM, 12, supplier.name, fill=True, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_text_color(0, 0, 0)
    pdf.set_font("Helvetica", "", 9)
    pdf.cell(
        PAGE_WIDTH_MM,
        LINE_HEIGHT_MM,
        f"{supplier.address}  |  Tel {supplier.phone}  |  Tax ID {supplier.tax_number}",
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.ln(4)
    write_line(pdf, "TAX INVOICE", size=14, bold=True)
    write_line(pdf, f"Inv #: {invoice.invoice_number}")
    write_line(pdf, f"Issue date: {format_date(require(invoice.invoice_date), 'modern')}")
    pdf.ln(2)
    bill_to(pdf)

    header = ("Item code", "Description", "Unit price", "Qty", "Total")
    rows = [
        (
            code,
            item.description,
            format_amount(item.unit_price),
            str(item.quantity),
            format_amount(item.line_total),
        )
        for code, item in zip(item_codes, invoice.line_items, strict=True)
    ]
    item_table(pdf, header, rows, col_widths=(24, 76, 30, 16, 34))

    totals(
        pdf,
        [
            ("Net total", format_amount(require(invoice.subtotal))),
            ("Sales Tax 16%", format_amount(require(invoice.tax))),
            ("Amount due", f"JOD {format_amount(require(invoice.total))}"),
        ],
    )
    footer_note(pdf, "Payment by bank transfer within 30 days of the issue date.")


def draw_local(pdf: FPDF, supplier: Supplier, invoice: Invoice) -> None:
    """Centered header, day-first dates, "JD", no thousands separators, row numbers."""
    for index, line in enumerate(supplier_lines(supplier)):
        write_line(pdf, line, size=15 if index == 0 else 9, bold=index == 0, align="C")
    pdf.ln(4)
    write_line(pdf, "Invoice", size=14, bold=True, align="C")
    write_line(pdf, f"No. {invoice.invoice_number}")
    write_line(pdf, f"Date: {format_date(require(invoice.invoice_date), 'local')}")
    pdf.ln(2)
    bill_to(pdf)

    header = ("#", "Item", "Qty", "Price (JD)", "Total (JD)")
    rows = [
        (
            str(number),
            item.description,
            str(item.quantity),
            format_amount(item.unit_price, thousands=False),
            format_amount(item.line_total, thousands=False),
        )
        for number, item in enumerate(invoice.line_items, start=1)
    ]
    item_table(pdf, header, rows, col_widths=(10, 95, 15, 30, 30))

    totals(
        pdf,
        [
            ("Net amount", f"{format_amount(require(invoice.subtotal), thousands=False)} JD"),
            ("GST 16%", f"{format_amount(require(invoice.tax), thousands=False)} JD"),
            ("Grand total", f"{format_amount(require(invoice.total), thousands=False)} JD"),
        ],
    )
    footer_note(pdf, "Goods sold are not returnable after 7 days.")


# --- Small drawing helpers ---


def new_page() -> FPDF:
    """An A4 page with 15 mm margins and a fixed creation date."""
    pdf = FPDF(format="A4")
    pdf.set_margins(15, 15, 15)
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.set_creation_date(FIXED_CREATION_DATE)
    pdf.add_page()
    return pdf


def require[T](value: T | None) -> T:
    """Fake invoices always have every field; fail loudly if one doesn't."""
    if value is None:
        raise ValueError("A fake invoice is missing a field it should always have")
    return value


def supplier_lines(supplier: Supplier) -> list[str]:
    return [
        supplier.name,
        supplier.address,
        f"Tel: {supplier.phone}",
        f"Tax No.: {supplier.tax_number}",
    ]


def write_line(pdf: FPDF, text: str, size: int = 10, bold: bool = False, align: str = "L") -> None:
    """One full-width line of text, then move to the next line."""
    pdf.set_font("Helvetica", "B" if bold else "", size)
    pdf.cell(PAGE_WIDTH_MM, LINE_HEIGHT_MM, text, align=align, new_x=XPos.LMARGIN, new_y=YPos.NEXT)


def text_block(
    pdf: FPDF,
    x: float,
    y: float,
    width: float,
    lines: list[str],
    bold_first: bool = False,
    align: str = "L",
) -> None:
    """Lines stacked in a column starting at (x, y); used for side-by-side headers."""
    for index, line in enumerate(lines):
        bold = bold_first and index == 0
        pdf.set_font("Helvetica", "B" if bold else "", 12 if bold else 9)
        pdf.set_xy(x, y + index * LINE_HEIGHT_MM)
        pdf.cell(width, LINE_HEIGHT_MM, line, align=align)
    pdf.set_xy(pdf.l_margin, y + len(lines) * LINE_HEIGHT_MM)


def bill_to(pdf: FPDF) -> None:
    write_line(pdf, "Bill to:", size=9, bold=True)
    for line in BILL_TO:
        write_line(pdf, line, size=9)
    pdf.ln(4)


def item_table(
    pdf: FPDF,
    header: tuple[str, ...],
    rows: list[tuple[str, ...]],
    col_widths: tuple[int, ...],
) -> None:
    """The line-item table: bold header row, numbers right-aligned."""
    pdf.set_font("Helvetica", "", 9)
    # Text columns ("Description", "Item", ...) left, number columns right.
    text_columns = {"Description", "Item", "Item code", "#"}
    alignments = tuple("LEFT" if name in text_columns else "RIGHT" for name in header)
    # Tables reuse the page's current fill color (the "modern" banner sets dark blue),
    # so set light grey for the header row and white for the rest explicitly.
    pdf.set_fill_color(255, 255, 255)
    header_style = FontFace(emphasis="BOLD", fill_color=(230, 230, 230))
    with pdf.table(
        col_widths=col_widths,
        text_align=alignments,
        line_height=LINE_HEIGHT_MM,
        headings_style=header_style,
    ) as table:
        header_row = table.row()
        for name in header:
            header_row.cell(name)
        for values in rows:
            row = table.row()
            for value in values:
                row.cell(value)
    pdf.ln(4)


def totals(pdf: FPDF, rows: list[tuple[str, str]]) -> None:
    """Label/value pairs at the bottom right; the last one (the total) in bold."""
    for index, (label, value) in enumerate(rows):
        is_last = index == len(rows) - 1
        pdf.set_font("Helvetica", "B" if is_last else "", 10)
        pdf.set_x(pdf.l_margin + 95)
        pdf.cell(45, LINE_HEIGHT_MM, label)
        pdf.cell(40, LINE_HEIGHT_MM, value, align="R", new_x=XPos.LMARGIN, new_y=YPos.NEXT)


def footer_note(pdf: FPDF, text: str) -> None:
    pdf.ln(8)
    write_line(pdf, text, size=8)
