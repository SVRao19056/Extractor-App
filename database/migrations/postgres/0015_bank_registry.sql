-- Banks registered by onboarding (user settings held in the database). Names are stored only as keyed hashes.
CREATE TABLE bank_registry (
  source       TEXT PRIMARY KEY,
  region       TEXT NOT NULL,
  currency     TEXT NOT NULL,
  profile      TEXT NOT NULL,
  overrides    TEXT NOT NULL,      -- JSON
  onboarded_at TEXT NOT NULL
);
-- Description to vendor and category, separately for each bank.
CREATE TABLE bank_vendor_map (
  source      TEXT NOT NULL,
  match_key   TEXT NOT NULL,
  description TEXT NOT NULL,
  vendor_name TEXT NOT NULL,
  category    TEXT NOT NULL,
  PRIMARY KEY (source, match_key)
);
