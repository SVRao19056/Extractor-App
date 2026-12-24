-- Keyed hash (HMAC-SHA256) of the bank name; NULL until backfilled.
ALTER TABLE statement_transaction ADD COLUMN source TEXT;
