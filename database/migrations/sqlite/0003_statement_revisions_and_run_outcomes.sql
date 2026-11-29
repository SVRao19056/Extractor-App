-- Allow multiple data revisions for one account/period while retaining an indexed identity lookup.
PRAGMA foreign_keys = OFF;
BEGIN;

CREATE TABLE statement_new (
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
  available_balance_minor    INTEGER
);
INSERT INTO statement_new
SELECT statement_id, run_id, region_code, currency_code, account_hash, holder_hash, hmac_key_id,
       branch_name, product_name, period_from, period_to, queried_at, source_timezone, ledger_balance_minor,
       overdraft_limit_minor, unavailable_balance_minor, reserved_balance_minor, authorised_balance_minor,
       available_balance_minor
FROM statement;
DROP TABLE statement;
ALTER TABLE statement_new RENAME TO statement;

CREATE INDEX ix_statement_identity
  ON statement(account_hash, period_from, period_to, currency_code);

CREATE VIEW v_import_run AS
SELECT run_id, input_file_name AS import_file_name,
       CASE status
         WHEN 'COMPLETED' THEN 'SUCCESS'
         WHEN 'DUPLICATE' THEN 'NO_ACTION'
         WHEN 'REJECTED' THEN 'FAILURE'
         WHEN 'FAILED' THEN 'FAILURE'
         ELSE status
       END AS outcome,
       COALESCE(rows_loaded, 0) AS rows_added,
       started_at, finished_at, reason_code
FROM extract_run;

COMMIT;
PRAGMA foreign_keys = ON;
