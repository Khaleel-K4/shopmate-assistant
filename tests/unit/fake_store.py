"""An in-memory stand-in for the customer tools' backend, shared by the tool and
agent unit tests. It applies the same ownership rule as the real SQL: an order is
only found when both the order id AND the customer id match.
"""

from datetime import UTC, datetime
from decimal import Decimal

from shopmate.db.orders import OrderDetails, OrderItemLine, OrderSummary
from shopmate.rag.store import RetrievedChunk
from shopmate.tools.customer_tools import ToolBackend

HALA = 19  # customer A
IBRAHIM = 30  # customer B

ORDERS = {
    1099: (
        HALA,
        OrderDetails(
            order_id=1099,
            status="shipped",
            payment_method="cash_on_delivery",
            shipping_city="Amman",
            total_jod=Decimal("580.000"),
            created_at=datetime(2026, 10, 27, tzinfo=UTC),
            items=(OrderItemLine("Samsung 55in TV", 1),),
        ),
    ),
    1049: (
        IBRAHIM,
        OrderDetails(
            order_id=1049,
            status="delivered",
            payment_method="card",
            shipping_city="Amman",
            total_jod=Decimal("99.990"),
            created_at=datetime(2026, 3, 2, tzinfo=UTC),
            items=(OrderItemLine("JBL Speaker", 1),),
        ),
    ),
}

CHUNK = RetrievedChunk("returns.md", "Return window", "You can return within 14 days.", 0.87)


class FakeBackend:
    """Records every call, and owns orders exactly like the real SQL does."""

    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.tickets: list[tuple] = []

    def search_policies(self, query: str) -> list[RetrievedChunk]:
        self.calls.append(("search_policies", query))
        return [CHUNK] if "return" in query.lower() else []

    def find_order(self, customer_id: int, order_id: int) -> OrderDetails | None:
        self.calls.append(("find_order", customer_id, order_id))
        owner, order = ORDERS.get(order_id, (None, None))
        return order if owner == customer_id else None

    def list_orders(self, customer_id: int, limit: int) -> list[OrderSummary]:
        self.calls.append(("list_orders", customer_id, limit))
        mine = [order for owner, order in ORDERS.values() if owner == customer_id]
        return [OrderSummary(o.order_id, o.status, o.total_jod, o.created_at) for o in mine[:limit]]

    def create_ticket(
        self, customer_id: int, subject: str, message: str, order_id: int | None
    ) -> int | None:
        self.calls.append(("create_ticket", customer_id, order_id))
        if order_id is not None and self.find_order(customer_id, order_id) is None:
            return None
        self.tickets.append((customer_id, subject, message, order_id))
        return 500 + len(self.tickets)

    def as_backend(self) -> ToolBackend:
        return ToolBackend(
            search_policies=self.search_policies,
            find_order=self.find_order,
            list_orders=self.list_orders,
            create_ticket=self.create_ticket,
        )
