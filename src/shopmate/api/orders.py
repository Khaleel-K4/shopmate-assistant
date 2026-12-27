"""Customer order views. The token supplies the owner for every database query."""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path

from shopmate.api.limits import RequestLimits, get_request_limits
from shopmate.auth.dependencies import require_customer
from shopmate.auth.tokens import TokenUser
from shopmate.db.orders import MAX_ORDER_ID, OrderDetails, OrderSummary
from shopmate.tools.customer_tools import ToolBackend, real_backend

router = APIRouter(prefix="/orders", tags=["orders"])
logger = logging.getLogger(__name__)
Store = Annotated[ToolBackend, Depends(real_backend)]


def owner(
    user: Annotated[TokenUser, Depends(require_customer)],
    limits: Annotated[RequestLimits, Depends(get_request_limits)],
) -> int:
    if user.customer_id is None:
        raise HTTPException(403, "Customers only")
    limits.light_request()
    return user.customer_id


@router.get("")
def recent_orders(customer: Annotated[int, Depends(owner)], store: Store) -> list[OrderSummary]:
    try:
        return store.list_orders(customer, 10)
    except Exception as error:
        logger.error("Listing orders failed (%s)", type(error).__name__)
        raise HTTPException(503, "Orders are temporarily unavailable.") from None


@router.get("/{order_id}")
def order_details(
    order_id: Annotated[int, Path(ge=1, le=MAX_ORDER_ID)],
    customer: Annotated[int, Depends(owner)],
    store: Store,
) -> OrderDetails:
    try:
        order = store.find_order(customer, order_id)
    except Exception as error:
        logger.error("Order lookup failed (%s)", type(error).__name__)
        raise HTTPException(503, "Orders are temporarily unavailable.") from None
    if order is None:
        raise HTTPException(404, "Order not found on your account.")
    return order
