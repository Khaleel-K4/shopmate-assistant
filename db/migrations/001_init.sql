-- 001_init.sql: core store tables (customers, products, orders, order_items, tickets).
--
-- Conventions used in every migration:
-- * Money is NUMERIC(10,3): the Jordanian dinar has 1000 fils, so prices need 3 decimals.
--   NUMERIC is exact; FLOAT would turn 0.1 + 0.2 into 0.30000000000000004.
-- * Timestamps are TIMESTAMPTZ (stored in UTC, shown in any time zone).
-- * Allowed values (statuses, payment methods) are CHECK constraints, so bad data is
--   rejected by the database itself, not only by Python code.
-- * IF NOT EXISTS is a safety net. The real "run once" guarantee comes from the
--   schema_migrations table kept by src/shopmate/db/migrations.py.

CREATE TABLE IF NOT EXISTS customers (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    full_name   TEXT        NOT NULL,
    email       TEXT        NOT NULL UNIQUE,
    phone       TEXT        NOT NULL,
    city        TEXT        NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS products (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    sku         TEXT          NOT NULL UNIQUE,
    name        TEXT          NOT NULL,
    category    TEXT          NOT NULL,
    price_jod   NUMERIC(10,3) NOT NULL CHECK (price_jod > 0),
    stock_qty   INTEGER       NOT NULL DEFAULT 0 CHECK (stock_qty >= 0),
    created_at  TIMESTAMPTZ   NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS orders (
    -- Starts at 1001 so order numbers look real in the chat ("order #1042").
    id              BIGINT GENERATED ALWAYS AS IDENTITY (START WITH 1001) PRIMARY KEY,
    -- No ON DELETE CASCADE: deleting a customer must never silently delete their orders.
    customer_id     BIGINT        NOT NULL REFERENCES customers (id),
    status          TEXT          NOT NULL CHECK (status IN (
                        'pending', 'processing', 'shipped', 'delivered', 'cancelled', 'returned'
                    )),
    payment_method  TEXT          NOT NULL CHECK (payment_method IN (
                        'cash_on_delivery', 'card', 'installments'
                    )),
    shipping_city   TEXT          NOT NULL,
    subtotal_jod    NUMERIC(10,3) NOT NULL CHECK (subtotal_jod >= 0),
    tax_jod         NUMERIC(10,3) NOT NULL CHECK (tax_jod >= 0),   -- 16% general sales tax
    total_jod       NUMERIC(10,3) NOT NULL,
    created_at      TIMESTAMPTZ   NOT NULL DEFAULT now(),
    -- The database refuses an order whose total doesn't add up.
    CONSTRAINT orders_total_adds_up CHECK (total_jod = subtotal_jod + tax_jod)
);

CREATE TABLE IF NOT EXISTS order_items (
    -- Items have no meaning without their order, so deleting an order deletes its items.
    order_id        BIGINT        NOT NULL REFERENCES orders (id) ON DELETE CASCADE,
    product_id      BIGINT        NOT NULL REFERENCES products (id),
    quantity        INTEGER       NOT NULL CHECK (quantity > 0),
    -- Price copied at purchase time: a later price change must not rewrite old orders.
    unit_price_jod  NUMERIC(10,3) NOT NULL CHECK (unit_price_jod > 0),
    -- One row per product per order (buying 3 of the same thing = quantity 3).
    PRIMARY KEY (order_id, product_id)
);

CREATE TABLE IF NOT EXISTS tickets (
    id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    customer_id  BIGINT      NOT NULL REFERENCES customers (id),
    -- Optional: not every ticket is about an order. That the order belongs to this
    -- customer is checked by the backend before inserting (architecture rule 2).
    order_id     BIGINT      REFERENCES orders (id),
    subject      TEXT        NOT NULL,
    message      TEXT        NOT NULL,
    status       TEXT        NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'closed')),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Postgres indexes primary keys automatically but not foreign keys.
-- These are the lookups the app does all the time ("orders of customer X").
-- (order_items needs none: its primary key already starts with order_id.)
CREATE INDEX IF NOT EXISTS orders_customer_id_idx ON orders (customer_id);
CREATE INDEX IF NOT EXISTS tickets_customer_id_idx ON tickets (customer_id);

-- Supabase publishes every table in the "public" schema through its REST Data API,
-- readable with the project's public anon key unless Row Level Security is on.
-- RLS on + no policies = that API sees nothing. Our backend connects as the table
-- owner, which RLS doesn't apply to, so the app is unaffected. Plain Postgres (CI)
-- accepts the same statements, so this file runs everywhere.
ALTER TABLE customers   ENABLE ROW LEVEL SECURITY;
ALTER TABLE products    ENABLE ROW LEVEL SECURITY;
ALTER TABLE orders      ENABLE ROW LEVEL SECURITY;
ALTER TABLE order_items ENABLE ROW LEVEL SECURITY;
ALTER TABLE tickets     ENABLE ROW LEVEL SECURITY;
