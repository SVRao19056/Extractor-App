-- Master (seed) table: statement description -> vendor and category (the "Conversion Ranges" tab).
CREATE TABLE vendor_master (
  master_id   BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  sort_order  INTEGER NOT NULL,
  description TEXT NOT NULL,
  match_key   TEXT NOT NULL,
  vendor_name TEXT,
  category    TEXT
);
CREATE INDEX ix_vendor_master_key ON vendor_master(match_key);

CREATE TABLE vendor_ignore (
  pattern TEXT PRIMARY KEY
);

-- Budgets seeded from the manual "Budget Link" tab; maintained budget items take precedence.
CREATE TABLE category_budget (
  major_category TEXT PRIMARY KEY,
  monthly_minor  BIGINT NOT NULL DEFAULT 0,
  shared_minor   BIGINT NOT NULL DEFAULT 0
);

-- Transaction table (the period tab, e.g. "Nov 24 to Dec 6").
CREATE TABLE budget_transaction (
  budget_txn_id  BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  transaction_id BIGINT,
  row_no         INTEGER NOT NULL DEFAULT 0,
  movement_date  TEXT NOT NULL,
  value_date     TEXT,
  description    TEXT NOT NULL,
  vendor_name    TEXT,
  category       TEXT,
  amount_minor   BIGINT NOT NULL,
  balance_minor  BIGINT,
  source         TEXT NOT NULL CHECK (source IN ('STATEMENT','ADJUSTMENT'))
);
CREATE INDEX ix_budget_txn_date ON budget_transaction(movement_date);
