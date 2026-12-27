-- 005_analytics.sql: read-only views + a read-only role for "Ask your data" (Phase 4).
--
-- The staff "Ask your data" feature runs SQL that an LLM wrote. Even after the SQL guard
-- (Phase 4.2) has checked it, it runs as a database user that physically CAN'T do harm:
--
-- * It logs in as its own role, shopmate_analytics. Not `SET ROLE` on the app's
--   connection: that session would still be `postgres` underneath, and a query like
--   SELECT set_config('role', 'postgres', false) could switch back. A role that logs in
--   on its own has nothing higher to switch back to.
-- * It can read ONLY the views in the `analytics` schema below: no GRANT on any table
--   in `public`, so users (password hashes), customers (names, emails, phones),
--   ticket texts and the chat memory tables give "permission denied".
-- * The views leave out personal data and free text written by customers.
-- * Role-level settings: every statement is cancelled after 5 s, and transactions are
--   read-only by default (a second layer behind the missing GRANTs).
--
-- Why a separate schema instead of views in `public`? Supabase publishes `public`
-- through its REST API, and a view runs with its OWNER's rights (postgres), which skip
-- RLS. A view in `public` could therefore leak the tables that RLS hides. `analytics`
-- is not exposed by that API.
--
-- The role is created here WITHOUT a login (NOLOGIN) because a password can't be
-- committed to git. scripts/migrate.py turns the login on with ANALYTICS_DB_PASSWORD
-- from .env (see src/shopmate/db/analytics_role.py).

-- Roles belong to the whole Postgres server, not to one database, and CREATE ROLE has
-- no IF NOT EXISTS. This makes the file safe on a server where the role already exists.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'shopmate_analytics') THEN
        CREATE ROLE shopmate_analytics NOLOGIN;
    END IF;
END
$$;

-- Applied by Postgres every time this role logs in.
ALTER ROLE shopmate_analytics SET statement_timeout = '5s';
ALTER ROLE shopmate_analytics SET default_transaction_read_only = on;

CREATE SCHEMA IF NOT EXISTS analytics;

-- Products: the catalogue. Nothing private here.
CREATE OR REPLACE VIEW analytics.products AS
SELECT
    id AS product_id,
    sku,
    name,
    category,
    price_jod,
    stock_qty
FROM products;

-- Orders: customer_id is kept (an opaque number, enough for "how many customers" or
-- "top customers by spend") but the customer's name, email and phone are not.
-- customer_city is where the customer lives; shipping_city is where the order went.
CREATE OR REPLACE VIEW analytics.orders AS
SELECT
    o.id AS order_id,
    o.customer_id,
    c.city AS customer_city,
    o.status,
    o.payment_method,
    o.shipping_city,
    o.subtotal_jod,
    o.tax_jod,
    o.total_jod,
    o.created_at AS ordered_at
FROM orders AS o
JOIN customers AS c ON c.id = o.customer_id;

-- Order lines with the product name and category already joined in, because almost
-- every sales question ("revenue by category") needs them. line_total_jod is computed
-- here once, so the generated SQL doesn't have to remember quantity * unit price.
CREATE OR REPLACE VIEW analytics.order_items AS
SELECT
    oi.order_id,
    oi.product_id,
    p.name AS product_name,
    p.category,
    oi.quantity,
    oi.unit_price_jod,
    oi.quantity * oi.unit_price_jod AS line_total_jod
FROM order_items AS oi
JOIN products AS p ON p.id = oi.product_id;

-- Tickets: counts and statuses only. subject and message are left out: they are free
-- text typed by customers, and could carry a prompt injection into the answer step.
CREATE OR REPLACE VIEW analytics.tickets AS
SELECT
    id AS ticket_id,
    customer_id,
    order_id,
    status,
    created_at
FROM tickets;

-- Suppliers we know (name_key and tax_number are internal and not needed for questions).
CREATE OR REPLACE VIEW analytics.suppliers AS
SELECT
    id AS supplier_id,
    name
FROM suppliers;

-- Supplier invoices, as printed. Left out: review_reasons (internal), the file name and
-- hash, and uploaded_by (a user id). supplier_name is kept because an unknown supplier
-- has no supplier_id; it's text from a PDF, so the answer step (4.4) must treat it as data.
CREATE OR REPLACE VIEW analytics.invoices AS
SELECT
    id AS invoice_id,
    supplier_id,
    supplier_name,
    invoice_number,
    invoice_date,
    subtotal_jod,
    tax_jod,
    total_jod,
    status,
    created_at AS uploaded_at
FROM invoices;

CREATE OR REPLACE VIEW analytics.invoice_items AS
SELECT
    invoice_id,
    line_number,
    description,
    quantity,
    unit_price_jod,
    line_total_jod
FROM invoice_items;

-- The ONLY privileges the role gets: look inside the schema, and SELECT the views.
-- No CREATE on the schema, so it can't add objects of its own.
GRANT USAGE ON SCHEMA analytics TO shopmate_analytics;
GRANT SELECT ON ALL TABLES IN SCHEMA analytics TO shopmate_analytics;
