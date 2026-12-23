-- Master (seed) table: statement description -> vendor and category (the "Conversion Ranges" tab).
CREATE TABLE vendor_master (
  master_id   INTEGER PRIMARY KEY AUTOINCREMENT,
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
  monthly_minor  INTEGER NOT NULL DEFAULT 0,
  shared_minor   INTEGER NOT NULL DEFAULT 0
);

-- Transaction table (the period tab, e.g. "Nov 24 to Dec 6").
CREATE TABLE budget_transaction (
  budget_txn_id  INTEGER PRIMARY KEY AUTOINCREMENT,
  transaction_id INTEGER,
  row_no         INTEGER NOT NULL DEFAULT 0,
  movement_date  TEXT NOT NULL,
  value_date     TEXT,
  description    TEXT NOT NULL,
  vendor_name    TEXT,
  category       TEXT,
  amount_minor   INTEGER NOT NULL,
  balance_minor  INTEGER,
  source         TEXT NOT NULL CHECK (source IN ('STATEMENT','ADJUSTMENT'))
);
CREATE INDEX ix_budget_txn_date ON budget_transaction(movement_date);
