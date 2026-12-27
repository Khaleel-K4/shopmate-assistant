-- 004_invoices.sql: supplier invoices extracted from PDFs, and the suppliers we know.
--
-- The big difference from orders: invoices are stored EXACTLY AS PRINTED, even when
-- their numbers are wrong. orders has CHECK (total = subtotal + tax) because we
-- compute those numbers ourselves; a supplier invoice is someone else's document, and
-- a wrong one is precisely what staff must see (status 'needs_review'). So there is
-- deliberately no arithmetic CHECK on invoices or invoice_items.

-- Suppliers we buy from. The "unknown supplier" review rule compares against this.
CREATE TABLE IF NOT EXISTS suppliers (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name        TEXT        NOT NULL,
    -- The name normalized by shopmate.invoices.review.normalize_supplier_name()
    -- (lower case, no punctuation, single spaces). UNIQUE: one row per supplier,
    -- however the name is punctuated.
    name_key    TEXT        NOT NULL UNIQUE,
    tax_number  TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS invoices (
    id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    -- NULL when the printed supplier isn't in `suppliers` (or no name was found).
    supplier_id     BIGINT        REFERENCES suppliers (id),
    -- The extracted fields, as printed. Any of them can be missing on a real invoice;
    -- a missing one is a review reason, not a reason to lose the invoice.
    supplier_name   TEXT,
    invoice_number  TEXT,
    invoice_date    DATE,
    currency        TEXT          NOT NULL CHECK (currency = 'JOD'),
    subtotal_jod    NUMERIC(10,3) CHECK (subtotal_jod >= 0),
    tax_jod         NUMERIC(10,3) CHECK (tax_jod >= 0),
    total_jod       NUMERIC(10,3) CHECK (total_jod >= 0),
    -- The duplicate-detection key from review.invoice_key(): normalized supplier name
    -- and invoice number. Indexed but NOT unique: a second invoice with the same
    -- number must still be saved, flagged 'duplicate_number', for staff to look at.
    supplier_key    TEXT,
    number_key      TEXT,
    status          TEXT          NOT NULL CHECK (status IN ('ok', 'needs_review')),
    -- A list of {"code": ..., "message": ...} from the review rules ([] when ok).
    review_reasons  JSONB         NOT NULL DEFAULT '[]',
    -- The uploaded file. UNIQUE hash: the very same file can't be saved twice.
    file_name       TEXT          NOT NULL,
    file_sha256     TEXT          NOT NULL UNIQUE CHECK (file_sha256 ~ '^[0-9a-f]{64}$'),
    -- Which staff account uploaded it (an audit trail).
    uploaded_by     BIGINT        NOT NULL REFERENCES users (id),
    created_at      TIMESTAMPTZ   NOT NULL DEFAULT now(),
    -- The status and the reasons must agree.
    CONSTRAINT invoices_status_matches_reasons CHECK (
        (status = 'ok' AND review_reasons = '[]'::jsonb)
        OR (status = 'needs_review' AND review_reasons <> '[]'::jsonb)
    )
);

CREATE TABLE IF NOT EXISTS invoice_items (
    -- Items only exist as part of their invoice, so they go with it if it's deleted.
    invoice_id      BIGINT        NOT NULL REFERENCES invoices (id) ON DELETE CASCADE,
    line_number     INTEGER       NOT NULL CHECK (line_number >= 1),
    description     TEXT          NOT NULL,
    quantity        INTEGER       NOT NULL CHECK (quantity > 0),
    unit_price_jod  NUMERIC(10,3) NOT NULL CHECK (unit_price_jod > 0),
    -- As printed: not necessarily quantity x unit price (see the top of this file).
    line_total_jod  NUMERIC(10,3) NOT NULL CHECK (line_total_jod >= 0),
    PRIMARY KEY (invoice_id, line_number)
);

-- The duplicate check looks up "same supplier, same number" on every save.
CREATE INDEX IF NOT EXISTS invoices_duplicate_key_idx ON invoices (supplier_key, number_key);
CREATE INDEX IF NOT EXISTS invoices_supplier_id_idx ON invoices (supplier_id);

-- Same reason as in 001_init.sql: hide the tables from Supabase's public REST API.
ALTER TABLE suppliers     ENABLE ROW LEVEL SECURITY;
ALTER TABLE invoices      ENABLE ROW LEVEL SECURITY;
ALTER TABLE invoice_items ENABLE ROW LEVEL SECURITY;
