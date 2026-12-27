"""What the model is told about the analytics views, for writing SQL (Phase 4.3).

The model can only write correct SQL about data it understands, so this module holds:
the 7 views and what each column means, the business rules (what "revenue" means, which
values a status can have, how dates work) and worked examples (question -> SQL).

It is structured data, not one long string, so tests can hold it to the truth:
* every view the SQL guard allows is described, with exactly the columns the database
  has (tests/integration/test_schema_description_db.py reads them from Postgres);
* every example passes the SQL guard AND runs on the database. A wrong example would
  teach the model wrong SQL, which is worse than no example.

describe_schema() turns it into the text that goes into the prompt (4.4).
Business decisions here were made by the owner on 2026-11-12 (see BUSINESS_RULES).
"""

from dataclasses import dataclass
from datetime import date

from shopmate.db.fake_data import REFERENCE_DATE

# "Today" for every analytics question. The demo data is generated up to the seed's
# REFERENCE_DATE (2026-11-01) and never moves, so code fixes the date the model works
# from, and the SQL guard refuses now() / current_date. That keeps "last month" meaning
# October 2026 on every day, so answers can be checked against known values (Phase 5).
# With live data this would be the real date, passed in the same way.
STORE_TODAY: date = REFERENCE_DATE.date()


@dataclass(frozen=True)
class Column:
    """One column of a view.

    `type` is spelled as Postgres reports it in information_schema.columns.data_type,
    so the integration test can compare it directly.
    """

    name: str
    type: str
    meaning: str


@dataclass(frozen=True)
class View:
    """One view in the analytics schema, as the model sees it."""

    name: str
    purpose: str
    columns: tuple[Column, ...]


@dataclass(frozen=True)
class Example:
    """A worked example: a staff question and SQL that answers it correctly."""

    question: str
    sql: str


MONEY = "numeric"
TIMESTAMP = "timestamp with time zone"

VIEWS: tuple[View, ...] = (
    View(
        name="products",
        purpose="The catalogue: one row per product we sell.",
        columns=(
            Column("product_id", "bigint", "Product id; order_items.product_id points here."),
            Column("sku", "text", "Product code, e.g. 'PH-001'."),
            Column("name", "text", "Product name, e.g. 'Apple iPhone 16 128GB'."),
            Column("category", "text", "Product category (values listed in the rules)."),
            Column("price_jod", MONEY, "Current shelf price in JOD, before tax."),
            Column("stock_qty", "integer", "Units in stock right now."),
        ),
    ),
    View(
        name="orders",
        purpose="One row per customer order.",
        columns=(
            Column("order_id", "bigint", "The order number, e.g. 1042."),
            Column("customer_id", "bigint", "Which customer ordered (a number; no names)."),
            Column("customer_city", "text", "City where the customer lives."),
            Column("status", "text", "Order status (values listed in the rules)."),
            Column("payment_method", "text", "How it was paid (values listed in the rules)."),
            Column("shipping_city", "text", "City the order was delivered to."),
            Column("subtotal_jod", MONEY, "Sum of the order's line totals, before tax."),
            Column("tax_jod", MONEY, "16% general sales tax on the subtotal."),
            Column("total_jod", MONEY, "subtotal_jod + tax_jod: what the customer paid."),
            Column("ordered_at", TIMESTAMP, "When the order was placed."),
        ),
    ),
    View(
        name="order_items",
        purpose="One row per product in an order (the order's lines).",
        columns=(
            Column("order_id", "bigint", "The order this line belongs to (orders.order_id)."),
            Column("product_id", "bigint", "The product (products.product_id)."),
            Column("product_name", "text", "Product name, copied from products."),
            Column("category", "text", "Product category, copied from products."),
            Column("quantity", "integer", "Units bought."),
            Column("unit_price_jod", MONEY, "Price per unit at the time of the order, before tax."),
            Column("line_total_jod", MONEY, "quantity * unit_price_jod, before tax."),
        ),
    ),
    View(
        name="tickets",
        purpose="Customer support tickets (no ticket text here, only facts).",
        columns=(
            Column("ticket_id", "bigint", "Ticket number."),
            Column("customer_id", "bigint", "Which customer opened it."),
            Column("order_id", "bigint", "The order it is about, or NULL."),
            Column("status", "text", "'open' or 'closed'."),
            Column("created_at", TIMESTAMP, "When the ticket was opened."),
        ),
    ),
    View(
        name="suppliers",
        purpose="The suppliers we buy from.",
        columns=(
            Column("supplier_id", "bigint", "Supplier id; invoices.supplier_id points here."),
            Column("name", "text", "Supplier name."),
        ),
    ),
    View(
        name="invoices",
        purpose="Supplier invoices uploaded by staff, with the numbers as printed on the PDF.",
        columns=(
            Column("invoice_id", "bigint", "Invoice id in our system."),
            Column("supplier_id", "bigint", "The known supplier, or NULL if not recognized."),
            Column("supplier_name", "text", "Supplier name as printed on the invoice."),
            Column("invoice_number", "text", "The supplier's invoice number."),
            Column("invoice_date", "date", "Date printed on the invoice."),
            Column("subtotal_jod", MONEY, "Subtotal as printed, before tax."),
            Column("tax_jod", MONEY, "Tax as printed."),
            Column("total_jod", MONEY, "Total as printed, tax included."),
            Column("status", "text", "'ok' or 'needs_review' (see the rules)."),
            Column("uploaded_at", TIMESTAMP, "When staff uploaded it."),
        ),
    ),
    View(
        name="invoice_items",
        purpose="One row per line on a supplier invoice, as printed.",
        columns=(
            Column("invoice_id", "bigint", "The invoice (invoices.invoice_id)."),
            Column("line_number", "integer", "Line position on the invoice, from 1."),
            Column("description", "text", "Item description as printed."),
            Column("quantity", "integer", "Units."),
            Column("unit_price_jod", MONEY, "Price per unit as printed."),
            Column("line_total_jod", MONEY, "Line total as printed (may be wrong)."),
        ),
    ),
)

# Values that really occur in the data (checked against the dev database 2026-11-12).
ORDER_STATUSES = ("pending", "processing", "shipped", "delivered", "cancelled", "returned")
PAYMENT_METHODS = ("cash_on_delivery", "card", "installments")
CATEGORIES = ("phones", "laptops", "tablets", "audio", "wearables", "tvs", "gaming", "accessories")
CITIES = (
    "Amman", "Irbid", "Zarqa", "Aqaba", "Salt", "Madaba",
    "Jerash", "Mafraq", "Karak", "Ajloun", "Ma'an", "Tafilah",
)  # fmt: skip


def business_rules(today: date) -> tuple[str, ...]:
    """The rules the model must follow, with `today` filled in."""
    return (
        f"Today's date is {today.isoformat()}. Never use now(), current_date or "
        "current_timestamp: write dates as literals, e.g. ordered_at >= DATE '2026-10-01'. "
        '"Last month" is the whole calendar month before today\'s month.',
        "Orders cover the 12 months before today.",
        "Money is in Jordanian dinars (JOD) with 3 decimals. Round shown amounts to 2 or 3.",
        "Sales tax is 16%. subtotal_jod is before tax, total_jod is after tax.",
        # Owner's decision: revenue excludes cancelled/returned orders and sales tax.
        "Revenue or sales, unless the question says otherwise: sum(orders.subtotal_jod) of "
        "orders whose status is not 'cancelled' or 'returned' (tax is not our income). "
        "Per product or category: sum(order_items.line_total_jod) joined to orders with "
        "the same status filter. Use total_jod only if the question asks to include tax.",
        f"Order status values: {', '.join(ORDER_STATUSES)}.",
        f"Payment method values: {', '.join(PAYMENT_METHODS)}.",
        f"Product category values (lower case): {', '.join(CATEGORIES)}.",
        f"City values: {', '.join(CITIES)}. In SQL, Ma'an is written 'Ma''an'.",
        "customer_city is where the customer lives; shipping_city is where the order went. "
        "Use shipping_city for questions about deliveries or where orders go.",
        # Owner's decision: invoice money includes every invoice, kept apart by status.
        "Invoice status 'needs_review' means a check failed (numbers that don't add up, "
        "an unknown supplier or a duplicate number), so its amounts may be wrong. For money "
        "questions about invoices, include every invoice but group by or show status, so "
        "reviewed and unreviewed amounts stay apart.",
        "invoices.supplier_id is NULL for suppliers we don't know; to name a supplier use "
        "coalesce(suppliers.name, invoices.supplier_name) with a LEFT JOIN on suppliers.",
    )


EXAMPLES: tuple[Example, ...] = (
    Example(
        question="What was our revenue last month?",
        sql=(
            "SELECT round(sum(subtotal_jod), 3) AS revenue_jod\n"
            "FROM orders\n"
            "WHERE status NOT IN ('cancelled', 'returned')\n"
            "  AND ordered_at >= DATE '2026-10-01' AND ordered_at < DATE '2026-11-01'"
        ),
    ),
    Example(
        question="Which product categories bring in the most revenue?",
        sql=(
            "SELECT oi.category, round(sum(oi.line_total_jod), 3) AS revenue_jod\n"
            "FROM order_items AS oi\n"
            "JOIN orders AS o ON o.order_id = oi.order_id\n"
            "WHERE o.status NOT IN ('cancelled', 'returned')\n"
            "GROUP BY oi.category\n"
            "ORDER BY revenue_jod DESC"
        ),
    ),
    Example(
        question="How many orders did we get each month over the last 6 months?",
        sql=(
            "SELECT date_trunc('month', ordered_at) AS month, count(*) AS orders\n"
            "FROM orders\n"
            "WHERE ordered_at >= DATE '2026-05-01' AND ordered_at < DATE '2026-11-01'\n"
            "GROUP BY month\n"
            "ORDER BY month"
        ),
    ),
    Example(
        question="What are our 5 best-selling products by units sold?",
        sql=(
            "SELECT oi.product_name, sum(oi.quantity) AS units_sold\n"
            "FROM order_items AS oi\n"
            "JOIN orders AS o ON o.order_id = oi.order_id\n"
            "WHERE o.status NOT IN ('cancelled', 'returned')\n"
            "GROUP BY oi.product_name\n"
            "ORDER BY units_sold DESC\n"
            "LIMIT 5"
        ),
    ),
    Example(
        question="Which products are almost out of stock?",
        sql=(
            "SELECT name, category, stock_qty\n"
            "FROM products\n"
            "WHERE stock_qty < 5\n"
            "ORDER BY stock_qty, name"
        ),
    ),
    Example(
        question="How much have we been invoiced by each supplier?",
        sql=(
            "SELECT coalesce(s.name, i.supplier_name) AS supplier, i.status,\n"
            "       count(*) AS invoices, round(sum(i.total_jod), 3) AS total_jod\n"
            "FROM invoices AS i\n"
            "LEFT JOIN suppliers AS s ON s.supplier_id = i.supplier_id\n"
            "GROUP BY supplier, i.status\n"
            "ORDER BY supplier, i.status"
        ),
    ),
    Example(
        question="كم طلباً أُلغي في الشهر الماضي؟",
        sql=(
            "SELECT count(*) AS cancelled_orders\n"
            "FROM orders\n"
            "WHERE status = 'cancelled'\n"
            "  AND ordered_at >= DATE '2026-10-01' AND ordered_at < DATE '2026-11-01'"
        ),
    ),
    Example(
        question="ما هي طرق الدفع الأكثر استخداماً في إربد؟",
        sql=(
            "SELECT payment_method, count(*) AS orders\n"
            "FROM orders\n"
            "WHERE shipping_city = 'Irbid'\n"
            "GROUP BY payment_method\n"
            "ORDER BY orders DESC"
        ),
    ),
)


def describe_schema(today: date = STORE_TODAY) -> str:
    """The text the SQL-writing prompt gets: views, rules and examples."""
    parts = ['Views you can query (PostgreSQL, schema "analytics"):']
    for view in VIEWS:
        parts.append(describe_view(view))
    parts.append("Rules:\n" + "\n".join(f"- {rule}" for rule in business_rules(today)))
    parts.append("Examples:\n" + "\n\n".join(describe_example(example) for example in EXAMPLES))
    return "\n\n".join(parts)


def describe_view(view: View) -> str:
    """One view as a short block: name and purpose, then one line per column."""
    lines = [f"analytics.{view.name}: {view.purpose}"]
    for column in view.columns:
        lines.append(f"  - {column.name} ({column.type}): {column.meaning}")
    return "\n".join(lines)


def describe_example(example: Example) -> str:
    """One worked example."""
    return f"Question: {example.question}\nSQL:\n{example.sql}"
