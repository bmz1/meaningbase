\set ON_ERROR_STOP on

-- Multi-tenant B2B SaaS invoicing sample: every customer-owned row carries account_id directly
-- or through a foreign key. Generated deterministically (setseed), so counts are reproducible.

BEGIN;

CREATE ROLE saas_reader LOGIN PASSWORD 'saas_readonly';
ALTER ROLE saas_reader IN DATABASE saas SET default_transaction_read_only = on;

CREATE SCHEMA saas;
COMMENT ON SCHEMA saas IS 'Multi-tenant invoicing app: four customer accounts, their customers, invoices, payments and support tickets.';

-- Lookups shared by every account.
CREATE TABLE saas.plans (
    plan_code TEXT PRIMARY KEY,
    plan_name TEXT NOT NULL,
    monthly_price NUMERIC(10, 2) NOT NULL
);
INSERT INTO saas.plans VALUES
    ('starter', 'Starter', 49), ('growth', 'Growth', 199), ('enterprise', 'Enterprise', 899);

CREATE TABLE saas.countries (
    country_code CHAR(2) PRIMARY KEY,
    country_name TEXT NOT NULL
);
INSERT INTO saas.countries VALUES
    ('US', 'United States'), ('GB', 'United Kingdom'), ('DE', 'Germany'), ('FR', 'France'),
    ('NL', 'Netherlands'), ('ES', 'Spain'), ('CA', 'Canada'), ('AU', 'Australia');

-- The tenants.
CREATE TABLE saas.accounts (
    account_id TEXT PRIMARY KEY,
    account_name TEXT NOT NULL,
    plan_code TEXT NOT NULL REFERENCES saas.plans,
    country_code CHAR(2) NOT NULL REFERENCES saas.countries,
    signed_up_on DATE NOT NULL
);
INSERT INTO saas.accounts VALUES
    ('acme', 'Acme Corp', 'enterprise', 'US', '2023-02-01'),
    ('globex', 'Globex', 'growth', 'GB', '2023-06-15'),
    ('initech', 'Initech', 'growth', 'DE', '2024-01-10'),
    ('umbrella', 'Umbrella Health', 'starter', 'FR', '2024-09-03');

CREATE TABLE saas.customers (
    customer_id INTEGER PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES saas.accounts,
    customer_name TEXT NOT NULL,
    contact_email TEXT NOT NULL,
    country_code CHAR(2) NOT NULL REFERENCES saas.countries,
    created_on DATE NOT NULL
);

CREATE TABLE saas.invoices (
    invoice_id INTEGER PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES saas.accounts,
    customer_id INTEGER NOT NULL REFERENCES saas.customers,
    issued_on DATE NOT NULL,
    due_on DATE NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('paid', 'open', 'overdue', 'void')),
    total_amount NUMERIC(12, 2) NOT NULL
);

-- Owned through their invoice only: no account_id column.
CREATE TABLE saas.invoice_lines (
    line_id INTEGER PRIMARY KEY,
    invoice_id INTEGER NOT NULL REFERENCES saas.invoices,
    product TEXT NOT NULL,
    quantity INTEGER NOT NULL,
    unit_price NUMERIC(10, 2) NOT NULL
);

CREATE TABLE saas.payments (
    payment_id INTEGER PRIMARY KEY,
    invoice_id INTEGER NOT NULL REFERENCES saas.invoices,
    paid_on DATE NOT NULL,
    amount NUMERIC(12, 2) NOT NULL,
    method TEXT NOT NULL
);

CREATE TABLE saas.support_tickets (
    ticket_id INTEGER PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES saas.accounts,
    customer_id INTEGER REFERENCES saas.customers,
    opened_on DATE NOT NULL,
    priority TEXT NOT NULL,
    status TEXT NOT NULL,
    resolved_on DATE
);

-- Never for customers, even though it carries account_id.
CREATE TABLE saas.internal_account_notes (
    note_id INTEGER PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES saas.accounts,
    csm_owner TEXT NOT NULL,
    churn_risk TEXT NOT NULL,
    note TEXT NOT NULL
);

CREATE TABLE saas.ops_audit_log (
    event_id INTEGER PRIMARY KEY,
    happened_at TIMESTAMPTZ NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL
);

SELECT setseed(0.42);

-- Each LATERAL references its outer row (`* 0`) so random() is evaluated per row, not once.

-- Customers: acme 40, globex 25, initech 12, umbrella 6.
INSERT INTO saas.customers
SELECT
    row_number() OVER () AS customer_id,
    a.account_id,
    initcap(a.account_id) || ' client ' || n,
    'billing' || n || '@' || a.account_id || '-client.example',
    (ARRAY['US', 'GB', 'DE', 'FR', 'NL', 'ES', 'CA', 'AU'])[1 + floor(random() * 8)::int],
    a.signed_up_on + (floor(random() * 300))::int
FROM (VALUES ('acme', 40), ('globex', 25), ('initech', 12), ('umbrella', 6)) AS s(account_id, size)
JOIN saas.accounts a USING (account_id)
CROSS JOIN LATERAL generate_series(1, s.size) AS n;

-- Two to eight invoices per customer during 2025.
INSERT INTO saas.invoices (invoice_id, account_id, customer_id, issued_on, due_on, status, total_amount)
SELECT
    row_number() OVER (ORDER BY c.customer_id, k),
    c.account_id,
    c.customer_id,
    d,
    d + 30,
    CASE
        WHEN r < 0.70 THEN 'paid'
        WHEN r < 0.85 THEN 'open'
        WHEN r < 0.96 THEN 'overdue'
        ELSE 'void'
    END,
    0
FROM saas.customers c
CROSS JOIN LATERAL generate_series(1, 2 + floor(random() * 7 + c.customer_id * 0)::int) AS k
CROSS JOIN LATERAL (
    SELECT DATE '2025-01-01' + floor(random() * 360 + k * 0)::int AS d, random() + k * 0 AS r
) AS x;

INSERT INTO saas.invoice_lines (line_id, invoice_id, product, quantity, unit_price)
SELECT
    row_number() OVER (ORDER BY i.invoice_id, k),
    i.invoice_id,
    (ARRAY['Subscription', 'Seats', 'Onboarding', 'Support plan', 'API usage'])[1 + floor(random() * 5)::int],
    1 + floor(random() * 10)::int,
    round((20 + random() * 480)::numeric, 2)
FROM saas.invoices i
CROSS JOIN LATERAL generate_series(1, 1 + floor(random() * 4 + i.invoice_id * 0)::int) AS k;

UPDATE saas.invoices i
SET total_amount = l.total
FROM (
    SELECT invoice_id, sum(quantity * unit_price) AS total
    FROM saas.invoice_lines
    GROUP BY invoice_id
) AS l
WHERE l.invoice_id = i.invoice_id;

INSERT INTO saas.payments (payment_id, invoice_id, paid_on, amount, method)
SELECT
    row_number() OVER (ORDER BY invoice_id),
    invoice_id,
    issued_on + floor(random() * 30)::int,
    total_amount,
    (ARRAY['card', 'bank_transfer', 'direct_debit'])[1 + floor(random() * 3)::int]
FROM saas.invoices
WHERE status = 'paid';

INSERT INTO saas.support_tickets (ticket_id, account_id, customer_id, opened_on, priority, status, resolved_on)
SELECT
    row_number() OVER (ORDER BY c.customer_id, k),
    c.account_id,
    c.customer_id,
    d,
    (ARRAY['low', 'normal', 'high', 'urgent'])[1 + floor(random() * 4)::int],
    CASE WHEN random() < 0.8 THEN 'resolved' ELSE 'open' END,
    NULL
FROM saas.customers c
CROSS JOIN LATERAL generate_series(0, floor(random() * 4 + c.customer_id * 0)::int) AS k
CROSS JOIN LATERAL (SELECT DATE '2025-01-01' + floor(random() * 360 + k * 0)::int AS d) AS x
WHERE k > 0;

UPDATE saas.support_tickets
SET resolved_on = opened_on + 1 + floor(random() * 10)::int
WHERE status = 'resolved';

INSERT INTO saas.internal_account_notes VALUES
    (1, 'acme', 'dana', 'low', 'Expansion likely: asked about SSO.'),
    (2, 'globex', 'lee', 'medium', 'Champion left in Q3.'),
    (3, 'initech', 'dana', 'high', 'Unhappy with invoice PDFs.'),
    (4, 'umbrella', 'sam', 'high', 'Trial-like usage, renewal at risk.');

INSERT INTO saas.ops_audit_log
SELECT n, TIMESTAMPTZ '2025-01-01' + n * INTERVAL '7 hours', 'system', 'nightly_sync'
FROM generate_series(1, 200) AS n;

COMMENT ON COLUMN saas.invoices.total_amount IS 'Invoice total including all lines, in USD.';
COMMENT ON COLUMN saas.invoices.status IS 'paid, open, overdue or void.';
COMMENT ON TABLE saas.internal_account_notes IS 'Customer success notes. Internal only.';

ANALYZE;

GRANT CONNECT ON DATABASE saas TO saas_reader;
GRANT USAGE ON SCHEMA saas TO saas_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA saas TO saas_reader;

COMMIT;
