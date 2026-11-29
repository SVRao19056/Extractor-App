-- 0001_core.sql (SQLite dialect). Matches documentation/04_LLD.md section 5.
CREATE TABLE IF NOT EXISTS schema_migration (
  version    TEXT PRIMARY KEY,
  checksum   TEXT NOT NULL,
  applied_at TEXT NOT NULL
);

CREATE TABLE extract_run (
  run_id            TEXT PRIMARY KEY,
  started_at        TEXT NOT NULL,
  finished_at       TEXT,
  environment       TEXT NOT NULL CHECK (environment IN ('dev','test','staging','prod')),
  app_version       TEXT NOT NULL,
  profile_id        TEXT NOT NULL,
  profile_version   TEXT NOT NULL,
  region_code       TEXT NOT NULL CHECK (length(region_code) = 2 AND region_code = upper(region_code)),
  currency_code     TEXT NOT NULL CHECK (length(currency_code) = 3 AND currency_code = upper(currency_code)),
  settings_digest   TEXT NOT NULL,
  hmac_key_id       TEXT NOT NULL,
  input_file_sha256 TEXT NOT NULL,
  input_file_name   TEXT NOT NULL,
  status            TEXT NOT NULL CHECK (status IN ('RUNNING','COMPLETED','REJECTED','FAILED','DUPLICATE')),
  reason_code       TEXT,
  rows_read         INTEGER,
  rows_loaded       INTEGER,
  warnings          INTEGER,
  pii_findings      INTEGER
);

CREATE TABLE statement (
  statement_id               TEXT PRIMARY KEY,
  run_id                     TEXT NOT NULL REFERENCES extract_run(run_id),
  region_code                TEXT NOT NULL,
  currency_code              TEXT NOT NULL,
  account_hash               TEXT NOT NULL,
  holder_hash                TEXT NOT NULL,
  hmac_key_id                TEXT NOT NULL,
  branch_name                TEXT,
  product_name               TEXT,
  period_from                TEXT NOT NULL,
  period_to                  TEXT NOT NULL,
  queried_at                 TEXT,
  source_timezone            TEXT,
  ledger_balance_minor       INTEGER,
  overdraft_limit_minor      INTEGER,
  unavailable_balance_minor  INTEGER,
  reserved_balance_minor     INTEGER,
  authorised_balance_minor   INTEGER,
  available_balance_minor    INTEGER,
  UNIQUE (account_hash, period_from, period_to, currency_code)
);

CREATE TABLE statement_transaction (
  transaction_id       INTEGER PRIMARY KEY AUTOINCREMENT,
  statement_id         TEXT NOT NULL REFERENCES statement(statement_id),
  row_no               INTEGER NOT NULL,
  movement_date        TEXT NOT NULL,
  value_date           TEXT NOT NULL,
  description          TEXT NOT NULL,
  amount_minor         INTEGER NOT NULL,
  ledger_balance_minor INTEGER NOT NULL,
  pii_flag             INTEGER NOT NULL DEFAULT 0 CHECK (pii_flag IN (0,1)),
  row_fingerprint      TEXT NOT NULL,
  UNIQUE (statement_id, row_no)
);
CREATE INDEX ix_txn_statement ON statement_transaction(statement_id);
CREATE INDEX ix_txn_movement_date ON statement_transaction(movement_date);
CREATE INDEX ix_txn_fingerprint ON statement_transaction(row_fingerprint);

CREATE TABLE pii_finding (
  finding_id     INTEGER PRIMARY KEY AUTOINCREMENT,
  statement_id   TEXT NOT NULL REFERENCES statement(statement_id),
  transaction_id INTEGER REFERENCES statement_transaction(transaction_id),
  field_name     TEXT NOT NULL,
  rule_id        TEXT NOT NULL,
  rule_source    TEXT NOT NULL CHECK (rule_source IN ('builtin','region','header_seed','user')),
  category       TEXT NOT NULL,
  span_start     INTEGER NOT NULL,
  span_end       INTEGER NOT NULL,
  action         TEXT NOT NULL CHECK (action IN ('redact','flag')),
  token          TEXT
);
CREATE INDEX ix_finding_statement ON pii_finding(statement_id);
CREATE INDEX ix_finding_rule ON pii_finding(rule_id);

CREATE TABLE source_heading_map (
  profile_id      TEXT NOT NULL,
  canonical_field TEXT NOT NULL,
  source_heading  TEXT NOT NULL,
  ordinal         INTEGER NOT NULL,
  PRIMARY KEY (profile_id, canonical_field)
);

CREATE TABLE audit_event (
  seq         INTEGER PRIMARY KEY AUTOINCREMENT,
  event_ts    TEXT NOT NULL,
  run_id      TEXT,
  actor       TEXT NOT NULL,
  event_type  TEXT NOT NULL,
  detail_json TEXT NOT NULL,
  prev_hash   TEXT NOT NULL,
  event_hash  TEXT NOT NULL
);
CREATE TRIGGER audit_no_update BEFORE UPDATE ON audit_event
BEGIN SELECT RAISE(ABORT, 'audit_event is append-only'); END;
CREATE TRIGGER audit_no_delete BEFORE DELETE ON audit_event
BEGIN SELECT RAISE(ABORT, 'audit_event is append-only'); END;
