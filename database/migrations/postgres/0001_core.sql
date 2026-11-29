-- 0001_core.sql (PostgreSQL dialect). UNTESTED: psycopg and a server were not available when written.
-- Run only under the migrator role. The application role gets INSERT and SELECT (and UPDATE on extract_run).
CREATE TABLE IF NOT EXISTS schema_migration (
  version    TEXT PRIMARY KEY,
  checksum   TEXT NOT NULL,
  applied_at TEXT NOT NULL
);

CREATE TABLE extract_run (
  run_id            TEXT PRIMARY KEY,
  started_at        TIMESTAMPTZ NOT NULL,
  finished_at       TIMESTAMPTZ,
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
  rows_read         BIGINT,
  rows_loaded       BIGINT,
  warnings          BIGINT,
  pii_findings      BIGINT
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
  period_from                DATE NOT NULL,
  period_to                  DATE NOT NULL,
  queried_at                 TEXT,
  source_timezone            TEXT,
  ledger_balance_minor       BIGINT,
  overdraft_limit_minor      BIGINT,
  unavailable_balance_minor  BIGINT,
  reserved_balance_minor     BIGINT,
  authorised_balance_minor   BIGINT,
  available_balance_minor    BIGINT,
  UNIQUE (account_hash, period_from, period_to, currency_code)
);

CREATE TABLE statement_transaction (
  transaction_id       BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  statement_id         TEXT NOT NULL REFERENCES statement(statement_id),
  row_no               INTEGER NOT NULL,
  movement_date        DATE NOT NULL,
  value_date           DATE NOT NULL,
  description          TEXT NOT NULL,
  amount_minor         BIGINT NOT NULL,
  ledger_balance_minor BIGINT NOT NULL,
  pii_flag             SMALLINT NOT NULL DEFAULT 0 CHECK (pii_flag IN (0,1)),
  row_fingerprint      TEXT NOT NULL,
  UNIQUE (statement_id, row_no)
);
CREATE INDEX ix_txn_statement ON statement_transaction(statement_id);
CREATE INDEX ix_txn_movement_date ON statement_transaction(movement_date);
CREATE INDEX ix_txn_fingerprint ON statement_transaction(row_fingerprint);

CREATE TABLE pii_finding (
  finding_id     BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  statement_id   TEXT NOT NULL REFERENCES statement(statement_id),
  transaction_id BIGINT REFERENCES statement_transaction(transaction_id),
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

-- event_ts stays TEXT: the exact string is part of the HMAC and must round-trip.
CREATE TABLE audit_event (
  seq         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  event_ts    TEXT NOT NULL,
  run_id      TEXT,
  actor       TEXT NOT NULL,
  event_type  TEXT NOT NULL,
  detail_json TEXT NOT NULL,
  prev_hash   TEXT NOT NULL,
  event_hash  TEXT NOT NULL
);
CREATE FUNCTION audit_event_append_only() RETURNS trigger AS $$
BEGIN RAISE EXCEPTION 'audit_event is append-only'; END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER audit_no_update BEFORE UPDATE OR DELETE ON audit_event
FOR EACH ROW EXECUTE FUNCTION audit_event_append_only();
