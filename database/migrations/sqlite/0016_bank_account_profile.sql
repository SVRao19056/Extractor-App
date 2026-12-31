-- One profile per bank and account: accounts of the same bank can differ in currency and layout.
CREATE TABLE bank_account_profile (
  source       TEXT NOT NULL,      -- keyed hash of the bank name
  account_hash TEXT NOT NULL,      -- keyed hash of the account number
  label        TEXT NOT NULL,      -- the user's nickname for the account, also its inbox folder
  region       TEXT NOT NULL,
  currency     TEXT NOT NULL,
  profile      TEXT NOT NULL,
  overrides    TEXT NOT NULL,
  onboarded_at TEXT NOT NULL,
  PRIMARY KEY (source, account_hash),
  UNIQUE (source, label)
);
INSERT INTO bank_account_profile
SELECT r.source, a.account_hash, 'account-' || substr(a.account_hash, 1, 8), r.region, r.currency, r.profile,
       r.overrides, r.onboarded_at
FROM bank_registry r JOIN (SELECT DISTINCT source, account_hash FROM bank_account) a ON a.source = r.source;
DROP TABLE bank_registry;
