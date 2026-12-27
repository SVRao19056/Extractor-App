-- Accounts the user has registered for a bank. Only keyed one-way hashes are stored.
CREATE TABLE bank_account (
  source       TEXT NOT NULL,   -- hash of the bank name
  account_hash TEXT NOT NULL,
  holder_hash  TEXT NOT NULL,
  enrolled_at  TEXT NOT NULL,
  PRIMARY KEY (source, account_hash, holder_hash)
);
