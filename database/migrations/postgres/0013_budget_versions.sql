-- Budget history: a version per change set, and one row per budget entry that changed in it.
CREATE TABLE budget_version (
  seq            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  version_id     TEXT NOT NULL UNIQUE,   -- V<UTC timestamp to the microsecond>
  created_at     TEXT NOT NULL,
  effective_from TEXT NOT NULL,          -- first day it applies; the first version applies from the start
  reason         TEXT NOT NULL
);
CREATE TABLE budget_change (
  version_id TEXT NOT NULL REFERENCES budget_version(version_id),
  entity     TEXT NOT NULL,
  entity_key TEXT NOT NULL,              -- JSON list identifying the entry
  operation  TEXT NOT NULL CHECK (operation IN ('add','update','delete')),
  data       TEXT,                       -- JSON of the entry after the change; NULL when deleted
  PRIMARY KEY (version_id, entity, entity_key)
);
