"""The customer chat's tools: search policies, look up own orders, open a ticket.

How identity stays out of the model's hands (architecture rule 2):
    tools = build_customer_tools(customer_id=user.customer_id)   # from the JWT
The tools are built fresh for every request, and each one "remembers" that
customer_id through a closure. Their input schemas (what the model sees and fills in)
have NO customer_id field, so there is nothing for the model, or a prompt injection,
to change. If a model sends a customer_id anyway, the schema drops it.

Every tool returns plain text for the model. Errors become a short, safe message
(only the operation and error type are logged), because an exception would end the whole chat turn.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated

from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field, StringConstraints

from shopmate.db.connection import get_connection
from shopmate.db.orders import (
    MAX_ORDER_ID,
    OrderDetails,
    OrderSummary,
    find_customer_order,
    list_customer_orders,
)
from shopmate.db.tickets import insert_ticket
from shopmate.rag.answer import format_excerpts
from shopmate.rag.pipeline import search_policies as search_policy_chunks
from shopmate.rag.store import RetrievedChunk

logger = logging.getLogger(__name__)

MAX_LISTED_ORDERS = 10
UNAVAILABLE_MESSAGE = "This service is temporarily unavailable. Please try again later."
NO_POLICY_FOUND_MESSAGE = "No matching policy text was found."

# Chunks scoring below this never reach the model. Measured, not guessed: see
# evals/reports/score_threshold.md. Questions our policies cover scored >= 0.81 and
# clearly unrelated ones (football, France) ~0.74. Questions that are close but not
# covered (gift cards, lockers) scored up to 0.84, so NO threshold can catch those:
# this is a coarse filter, and the model's NO_ANSWER is the main "not sure" signal.
MIN_POLICY_SCORE = 0.78


# --- What the tools call (real functions in the app, fakes in unit tests) -----------


@dataclass(frozen=True)
class ToolBackend:
    """The backend functions behind the tools. Each takes customer_id explicitly."""

    search_policies: Callable[[str], list[RetrievedChunk]]
    # (customer_id, order_id) -> the order, or None if missing / not theirs
    find_order: Callable[[int, int], OrderDetails | None]
    # (customer_id, limit) -> newest orders first
    list_orders: Callable[[int, int], list[OrderSummary]]
    # (customer_id, subject, message, order_id) -> ticket id, or None if the order
    # is missing / not theirs (then no ticket is created)
    create_ticket: Callable[[int, str, str, int | None], int | None]


def real_backend() -> ToolBackend:
    """The functions that hit the real database, embedding model and LLM."""

    def find_order(customer_id: int, order_id: int) -> OrderDetails | None:
        with get_connection() as conn:
            return find_customer_order(conn, customer_id, order_id)

    def list_orders(customer_id: int, limit: int) -> list[OrderSummary]:
        with get_connection() as conn:
            return list_customer_orders(conn, customer_id, limit)

    def create_ticket(
        customer_id: int, subject: str, message: str, order_id: int | None
    ) -> int | None:
        # One connection = one transaction: the ownership check and the insert
        # are committed together.
        with get_connection() as conn:
            return insert_ticket(conn, customer_id, subject, message, order_id)

    return ToolBackend(
        search_policies=search_policy_chunks,
        find_order=find_order,
        list_orders=list_orders,
        create_ticket=create_ticket,
    )


# --- What the model sees: one input schema per tool ---------------------------------
# Field descriptions are part of the prompt: the model reads them to fill in calls.

OrderId = Annotated[int, Field(ge=1, le=MAX_ORDER_ID)]
PolicyQuery = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
TicketSubject = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=3, max_length=120)
]
TicketMessage = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=10, max_length=2000)
]


class SearchPoliciesInput(BaseModel):
    query: PolicyQuery = Field(
        description="What to look up in the store policies, written in English."
    )


class GetOrderStatusInput(BaseModel):
    order_id: OrderId = Field(description="The order number, e.g. 1042 for order #1042.")


class ListMyOrdersInput(BaseModel):
    limit: int = Field(
        default=5, ge=1, le=MAX_LISTED_ORDERS, description="How many recent orders to list."
    )


class CreateSupportTicketInput(BaseModel):
    subject: TicketSubject = Field(description="A short title for the problem.")
    message: TicketMessage = Field(
        description="The customer's problem in their own words, with useful details."
    )
    order_id: OrderId | None = Field(
        default=None, description="The related order number, if the problem is about an order."
    )


# --- Turning results into text for the model ----------------------------------------


def order_not_found_message(order_id: int) -> str:
    """The ONE message for both a missing order and someone else's order."""
    return f"No order #{order_id} was found on your account."


def format_order(order: OrderDetails) -> str:
    items = ", ".join(f"{item.quantity} x {item.product_name}" for item in order.items)
    return (
        f"Order #{order.order_id}\n"
        f"Status: {order.status}\n"
        f"Placed on: {order.created_at:%Y-%m-%d}\n"
        f"Shipping city: {order.shipping_city}\n"
        f"Payment method: {order.payment_method}\n"
        f"Items: {items}\n"
        f"Total: {order.total_jod} JOD (including 16% sales tax)"
    )


def format_order_list(orders: list[OrderSummary]) -> str:
    if not orders:
        return "You have no orders yet."
    lines = [
        f"#{order.order_id} | {order.status} | placed {order.created_at:%Y-%m-%d} | "
        f"{order.total_jod} JOD"
        for order in orders
    ]
    return "Your most recent orders (newest first):\n" + "\n".join(lines)


# --- The tools ----------------------------------------------------------------------


def build_customer_tools(customer_id: int, backend: ToolBackend | None = None) -> list[BaseTool]:
    """Build the tools for ONE logged-in customer.

    `customer_id` must come from the verified token, never from the conversation.
    """
    backend = backend or real_backend()

    def search_policies(query: str) -> tuple[str, list[RetrievedChunk]]:
        """Return (text for the model, the chunks themselves).

        The chunks travel along as the tool message's "artifact": the model never
        sees it, but later code can, e.g. to check citations or retrieval scores.
        """
        try:
            found = backend.search_policies(query)
        except Exception as error:
            logger.error("search_policies failed (%s)", type(error).__name__)
            return UNAVAILABLE_MESSAGE, []
        chunks = [chunk for chunk in found if chunk.score >= MIN_POLICY_SCORE]
        if not chunks:
            return NO_POLICY_FOUND_MESSAGE, []
        return format_excerpts(chunks), chunks

    def get_order_status(order_id: int) -> str:
        try:
            order = backend.find_order(customer_id, order_id)
        except Exception as error:
            logger.error("get_order_status failed (%s)", type(error).__name__)
            return UNAVAILABLE_MESSAGE
        if order is None:
            return order_not_found_message(order_id)
        return format_order(order)

    def list_my_orders(limit: int = 5) -> str:
        try:
            orders = backend.list_orders(customer_id, limit)
        except Exception as error:
            logger.error("list_my_orders failed (%s)", type(error).__name__)
            return UNAVAILABLE_MESSAGE
        return format_order_list(orders)

    def create_support_ticket(subject: str, message: str, order_id: int | None = None) -> str:
        try:
            ticket_id = backend.create_ticket(customer_id, subject, message, order_id)
        except Exception as error:
            logger.error("create_support_ticket failed (%s)", type(error).__name__)
            return UNAVAILABLE_MESSAGE
        if ticket_id is None:
            # Only happens when order_id isn't theirs (or doesn't exist).
            return f"{order_not_found_message(order_id)} No ticket was created."
        return f"Support ticket #{ticket_id} was created. Our team will reply by email."

    return [
        StructuredTool.from_function(
            func=search_policies,
            name="search_policies",
            description=(
                "Search the store's policy documents (returns, warranty, delivery, payment, "
                "installments, cancellation, privacy, branches and opening hours). "
                "Returns excerpts tagged with their file name, for citing."
            ),
            args_schema=SearchPoliciesInput,
            response_format="content_and_artifact",
        ),
        StructuredTool.from_function(
            func=get_order_status,
            name="get_order_status",
            description=(
                "Get the status, date, items and total of one of the logged-in customer's "
                "own orders, by order number."
            ),
            args_schema=GetOrderStatusInput,
        ),
        StructuredTool.from_function(
            func=list_my_orders,
            name="list_my_orders",
            description=(
                "List the logged-in customer's most recent orders with their numbers and "
                "statuses. Use it when the customer doesn't know an order number."
            ),
            args_schema=ListMyOrdersInput,
        ),
        StructuredTool.from_function(
            func=create_support_ticket,
            name="create_support_ticket",
            description=(
                "Open a support ticket for the logged-in customer, so a human from our team "
                "follows up by email. Use it only after the customer agreed to open one."
            ),
            args_schema=CreateSupportTicketInput,
        ),
    ]
