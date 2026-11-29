-- Allow multiple data revisions for one account/period while retaining an indexed identity lookup.
ALTER TABLE statement
  DROP CONSTRAINT statement_account_hash_period_from_period_to_currency_code_key;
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
