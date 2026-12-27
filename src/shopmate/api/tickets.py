"""POST /tickets: the customer confirmed "yes, open a support ticket" (step 2.5).

Why a button + this endpoint, instead of the customer typing "yes" in the chat:
* Consent is a real click by the logged-in customer. Text in the conversation (or a
  prompt injection hidden in it) can't fake that click.
* No LLM call: the ticket is written by plain backend code, for free.
* It works without conversation memory (that arrives in step 2.6).

The customer_id comes from the token, never from the request body (rule 2).
"""

import logging
from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from shopmate.api.limits import RequestLimits, get_request_limits
from shopmate.api.schemas import TicketRequest, TicketResponse
from shopmate.auth.dependencies import require_customer
from shopmate.auth.tokens import TokenUser
from shopmate.db.connection import get_connection
from shopmate.db.tickets import insert_ticket
from shopmate.tools.customer_tools import order_not_found_message

logger = logging.getLogger(__name__)

router = APIRouter(tags=["tickets"])

# Every ticket from the button gets this subject; the message is the question itself.
CHAT_TICKET_SUBJECT = "Question the chat assistant couldn't answer"
UNAVAILABLE_MESSAGE = "Tickets can't be created right now. Please try again in a minute."

# (customer_id, subject, message, order_id) -> ticket id, or None if the order isn't theirs
TicketCreator = Callable[[int, str, str, int | None], int | None]


def create_ticket_in_db(
    customer_id: int, subject: str, message: str, order_id: int | None
) -> int | None:
    """Write the ticket with the real database (ownership check + insert, one transaction)."""
    with get_connection() as conn:
        return insert_ticket(conn, customer_id, subject, message, order_id)


def get_ticket_creator() -> TicketCreator:
    """FastAPI dependency: how tickets are written. Tests replace it with a fake."""
    return create_ticket_in_db


@router.post("/tickets", status_code=status.HTTP_201_CREATED)
def open_ticket(
    request: TicketRequest,
    user: Annotated[TokenUser, Depends(require_customer)],
    create_ticket: Annotated[TicketCreator, Depends(get_ticket_creator)],
    limits: Annotated[RequestLimits, Depends(get_request_limits)],
) -> TicketResponse:
    """Open a support ticket for the logged-in customer (429 if sent too fast)."""
    # require_customer already refused staff, and tokens.py refuses a customer token
    # without a customer_id. Checked again here so the type is clear to every reader.
    if user.customer_id is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Customers only")
    limits.light_request()

    try:
        ticket_id = create_ticket(
            user.customer_id, CHAT_TICKET_SUBJECT, request.message, request.order_id
        )
    except Exception as error:
        logger.error("Creating a ticket failed (%s)", type(error).__name__)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, UNAVAILABLE_MESSAGE) from None

    if ticket_id is None:
        # The order is missing or someone else's: the same words as the chat tools.
        raise HTTPException(status.HTTP_404_NOT_FOUND, order_not_found_message(request.order_id))
    return TicketResponse(ticket_id=ticket_id)
