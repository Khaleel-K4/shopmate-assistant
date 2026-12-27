-- 003_users.sql: login accounts (customers and staff).
--
-- Why a separate table instead of a password column on customers?
-- * Password hashes live in exactly one table. The read-only analytics role (Phase 4)
--   simply gets no access to it, so "it can never see password hashes" is one missing
--   GRANT, not a column-level rule that is easy to get wrong.
-- * Staff are users but not customers: they have no orders and no city.

CREATE TABLE IF NOT EXISTS users (
    id             BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    -- Stored in lower case so "Ali@Example.com" and "ali@example.com" are one account.
    email          TEXT        NOT NULL UNIQUE CHECK (email = lower(email)),
    -- An Argon2id hash string (algorithm, settings, salt and hash in one value).
    -- Never the password itself.
    password_hash  TEXT        NOT NULL,
    role           TEXT        NOT NULL CHECK (role IN ('customer', 'staff')),
    -- UNIQUE: one login per customer. No ON DELETE CASCADE, like orders.
    customer_id    BIGINT      UNIQUE REFERENCES customers (id),
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- A customer login must point at its customer row; a staff login must not.
    -- The JWT copies customer_id from here, and every order lookup trusts it.
    CONSTRAINT users_customer_id_matches_role CHECK (
        (role = 'customer' AND customer_id IS NOT NULL)
        OR (role = 'staff' AND customer_id IS NULL)
    )
);

-- Same reason as in 001_init.sql: hide the table from Supabase's public REST API.
ALTER TABLE users ENABLE ROW LEVEL SECURITY;
