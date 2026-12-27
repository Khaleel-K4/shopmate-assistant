"""Supplier invoices for staff: upload a PDF (step 3.6), and list the saved ones (6.6).

GET /staff/invoices lists the newest saved invoices with their line items. It is a
plain database read (no LLM), so it gets the light rate limit, not the AI budget.

POST /staff/invoices: the order of checks, cheapest first, so nothing expensive runs
for a bad request:
1. Staff token (401 / 403), via require_staff.
2. Rate limits and today's AI budget (429), api/limits.py. A bad file still counts as
   one request, so sending bad files fast is limited too.
3. Size (413) and "is it really a PDF?" (400): the file's first bytes must be
   "%PDF-". The Content-Type header is ignored, because the client chooses it.
4. Public demo: match the PDF bytes against the three approved samples.
5. Only then the processor: hash -> (LLM extraction) -> review -> save
   (invoices/processing.py).

Known limit (docs/security.md): FastAPI receives the whole upload before this code
runs, so the size check protects the LLM and the database, not the server's network
or disk. The hosting proxy's request size limit is the real guard against huge files.
"""

import hashlib
import logging
from collections.abc import Callable
from pathlib import PurePosixPath
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status

from shopmate.api.limits import RequestLimits, get_request_limits
from shopmate.api.schemas import (
    InvoiceUploadResponse,
    ReviewReasonResponse,
    SavedInvoiceListResponse,
    SavedInvoiceResponse,
)
from shopmate.auth.dependencies import require_staff
from shopmate.auth.tokens import TokenUser
from shopmate.config import sample_invoices_only
from shopmate.db.connection import get_connection
from shopmate.db.invoices import MAX_LISTED_INVOICES, InvoiceListEntry, list_saved_invoices
from shopmate.invoices.demo import SAMPLE_NAMES
from shopmate.invoices.extraction import (
    ExtractionError,
    ExtractionUnavailableError,
    extract_invoice_from_pdf,
)
from shopmate.invoices.pdf_text import PdfTextError
from shopmate.invoices.processing import UploadOutcome, process_invoice_upload
from shopmate.llm import get_chat_model
from shopmate.observability import trace_request

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/staff", tags=["staff"])

# Real supplier invoices are well under 1 MB; 5 MB leaves room for scanned logos.
MAX_UPLOAD_BYTES = 5 * 1024 * 1024
# Every PDF file starts with these bytes ("magic number").
PDF_SIGNATURE = b"%PDF-"
MAX_FILE_NAME_CHARS = 200
DEFAULT_FILE_NAME = "invoice.pdf"

UNREADABLE_MESSAGE = (
    "The invoice could not be read automatically. Please check the file or enter it by hand."
)
UNAVAILABLE_MESSAGE = "Invoice processing is temporarily unavailable. Please try again in a minute."
LIST_UNAVAILABLE_MESSAGE = "The saved invoices can't be loaded right now. Please try again."

# (pdf bytes, cleaned file name, uploading staff user id) -> outcome
InvoiceProcessor = Callable[[bytes, str, int], UploadOutcome]
# () -> the newest saved invoices, newest first
InvoiceLister = Callable[[], list[InvoiceListEntry]]


def list_from_db() -> list[InvoiceListEntry]:
    """The real lister: the newest saved invoices from the database."""
    with get_connection() as conn:
        return list_saved_invoices(conn, MAX_LISTED_INVOICES, samples_only=sample_invoices_only())


def get_invoice_lister() -> InvoiceLister:
    """FastAPI dependency: what lists the saved invoices. Tests replace it with a fake."""
    return list_from_db


@router.get(
    "/invoices",
    # Auth as a route dependency: the endpoint doesn't need to know who the user is,
    # only that they are staff. It runs before the body, so 401/403 come before 429.
    dependencies=[Depends(require_staff)],
    responses={
        401: {"description": "Not logged in"},
        403: {"description": "Not a staff account"},
        429: {"description": "Too many requests from this visitor (see Retry-After)"},
        503: {"description": "The database is unavailable"},
    },
)
def list_invoices(
    list_saved: Annotated[InvoiceLister, Depends(get_invoice_lister)],
    limits: Annotated[RequestLimits, Depends(get_request_limits)],
) -> SavedInvoiceListResponse:
    """The newest saved invoices (newest first), with review reasons and line items."""
    limits.light_request()
    try:
        entries = list_saved()
    except Exception as error:
        logger.error("Listing the saved invoices failed (%s)", type(error).__name__)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, LIST_UNAVAILABLE_MESSAGE) from None
    return SavedInvoiceListResponse(
        invoices=[saved_invoice_response(entry) for entry in entries],
        limit=MAX_LISTED_INVOICES,
    )


def saved_invoice_response(entry: InvoiceListEntry) -> SavedInvoiceResponse:
    """One list entry in the response's shape."""
    return SavedInvoiceResponse(
        invoice_id=entry.invoice_id,
        uploaded_at=entry.uploaded_at,
        file_name=entry.file_name,
        status=entry.status,
        reasons=[ReviewReasonResponse(code=r.code, message=r.message) for r in entry.reasons],
        invoice=entry.invoice,
    )


def process_with_db_and_llm(pdf_bytes: bytes, file_name: str, uploaded_by: int) -> UploadOutcome:
    """The real processor: the main LLM for extraction, the real database for saving."""
    model = get_chat_model("main")
    # autocommit: required by process_invoice_upload, so no transaction stays open
    # during the slow LLM call.
    with get_connection(autocommit=True) as conn:
        return process_invoice_upload(
            conn,
            pdf_bytes,
            file_name,
            uploaded_by,
            extract=lambda data: extract_invoice_from_pdf(data, model),
        )


def get_invoice_processor() -> InvoiceProcessor:
    """FastAPI dependency: what processes an upload. Tests replace it with a fake."""
    return process_with_db_and_llm


@router.post(
    "/invoices",
    status_code=status.HTTP_201_CREATED,
    responses={
        200: {"description": "This exact file was uploaded before; the saved invoice is returned"},
        400: {"description": "Unusable PDF or file outside the demo's approved samples"},
        401: {"description": "Not logged in"},
        403: {"description": "Not a staff account"},
        413: {"description": f"File larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB"},
        422: {"description": "The invoice could not be read automatically"},
        429: {"description": "Over a rate limit or today's AI budget (see Retry-After)"},
        503: {"description": "The AI service or the database is unavailable"},
    },
)
def upload_invoice(
    file: Annotated[UploadFile, File(description="Supplier invoice as a PDF")],
    user: Annotated[TokenUser, Depends(require_staff)],
    process: Annotated[InvoiceProcessor, Depends(get_invoice_processor)],
    limits: Annotated[RequestLimits, Depends(get_request_limits)],
    response: Response,
) -> InvoiceUploadResponse:
    """Extract, review and save a supplier invoice PDF.

    A plain `def` (not `async def`): extraction blocks on the LLM and the database,
    and FastAPI runs plain functions in a thread pool.
    """
    with limits.ai_request(user.user_id):
        pdf_bytes = read_upload(file)
        if sample_invoices_only():
            # Never store a visitor-supplied filename in the shared demo or its traces.
            sample_name = SAMPLE_NAMES.get(hashlib.sha256(pdf_bytes).hexdigest())
            if sample_name is None:
                raise HTTPException(400, "The public demo accepts only the three sample invoices.")
            file_name = sample_name
        else:
            file_name = clean_file_name(file.filename)
        outcome = process_upload(process, pdf_bytes, file_name, user.user_id)

    if outcome.already_uploaded:
        response.status_code = status.HTTP_200_OK
    return InvoiceUploadResponse(
        invoice_id=outcome.invoice_id,
        status=outcome.status,
        reasons=[ReviewReasonResponse(code=r.code, message=r.message) for r in outcome.reasons],
        already_uploaded=outcome.already_uploaded,
        invoice=outcome.invoice,
    )


def process_upload(
    process: InvoiceProcessor, pdf_bytes: bytes, file_name: str, user_id: int
) -> UploadOutcome:
    """Run the processor, turning its failures into the endpoint's HTTP errors."""
    try:
        # One Langfuse trace per upload (a no-op without Langfuse keys). The PDF itself is
        # not sent, only its name and size; the extraction call carries the PDF's text.
        upload_info = {"file_name": file_name, "bytes": len(pdf_bytes)}
        with trace_request("invoice upload", user_id, request_input=upload_info) as trace:
            outcome = process(pdf_bytes, file_name, user_id)
            trace.set_output(
                {
                    "invoice_id": outcome.invoice_id,
                    "status": outcome.status,
                    "already_uploaded": outcome.already_uploaded,
                }
            )
    except PdfTextError as error:
        # Our own, user-friendly messages ("This PDF has no text (is it a scan?)...").
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(error)) from None
    except ExtractionError as error:
        logger.warning("Invoice extraction failed (%s)", type(error).__name__)
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, UNREADABLE_MESSAGE) from None
    except ExtractionUnavailableError as error:
        logger.warning("LLM unavailable during invoice extraction (%s)", type(error).__name__)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, UNAVAILABLE_MESSAGE) from None
    except Exception as error:
        logger.error("Processing invoice failed (%s)", type(error).__name__)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, UNAVAILABLE_MESSAGE) from None
    return outcome


def read_upload(file: UploadFile) -> bytes:
    """Read the file, refusing empty files, files over the limit, and non-PDFs."""
    # Read one byte more than allowed: if we get it, the file is too big. We never
    # load more than the limit + 1 byte into memory.
    data = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        limit_mb = MAX_UPLOAD_BYTES // (1024 * 1024)
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE, f"The file is larger than {limit_mb} MB"
        )
    if not data:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "The file is empty")
    if not data.startswith(PDF_SIGNATURE):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "The file is not a PDF")
    return data


def clean_file_name(raw_name: str | None) -> str:
    """Keep only a safe, printable base name: "../../x.pdf" -> "x.pdf".

    The name is stored and shown to staff; it is never used as a path on disk.
    Backslashes count as separators too, for names sent from Windows.
    """
    name = PurePosixPath((raw_name or "").replace("\\", "/")).name
    name = "".join(char for char in name if char.isprintable()).strip()
    return name[:MAX_FILE_NAME_CHARS] or DEFAULT_FILE_NAME
