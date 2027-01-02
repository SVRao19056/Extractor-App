CREATE TABLE identity_user (
  user_id       TEXT PRIMARY KEY,
  email_hash    TEXT NOT NULL UNIQUE,
  phone_hash    TEXT NOT NULL,
  password_hash TEXT NOT NULL,
  default_mfa   TEXT NOT NULL,
  methods_json  TEXT NOT NULL,
  status        TEXT NOT NULL,
  created_at    TEXT NOT NULL,
  updated_at    TEXT NOT NULL
);

CREATE TABLE identity_breadcrumb (
  breadcrumb_id TEXT PRIMARY KEY,
  user_id       TEXT NOT NULL,
  breadcrumb_hash TEXT NOT NULL,
  city_hash     TEXT NOT NULL,
  region_hash   TEXT NOT NULL,
  country_hash  TEXT NOT NULL,
  is_proxy      INTEGER NOT NULL CHECK (is_proxy IN (0, 1)),
  confidence    REAL NOT NULL CHECK (confidence >= 0 AND confidence <= 1),
  browser_hash  TEXT NOT NULL,
  os_hash       TEXT NOT NULL,
  device_hash   TEXT NOT NULL,
  observed_at   TEXT NOT NULL,
  FOREIGN KEY (user_id) REFERENCES identity_user(user_id)
);

CREATE TABLE identity_signin_history (
  history_id        TEXT PRIMARY KEY,
  user_id           TEXT NOT NULL,
  attempted_at      TEXT NOT NULL,
  outcome           TEXT NOT NULL,
  breadcrumb_hash   TEXT NOT NULL,
  matched_fields_json   TEXT NOT NULL,
  mismatched_fields_json TEXT NOT NULL,
  trust_decision    TEXT NOT NULL,
  FOREIGN KEY (user_id) REFERENCES identity_user(user_id)
);

CREATE TABLE identity_update_state (
  user_id      TEXT NOT NULL,
  state_key    TEXT NOT NULL,
  state_hash   TEXT NOT NULL,
  updated_at   TEXT NOT NULL,
  PRIMARY KEY (user_id, state_key),
  FOREIGN KEY (user_id) REFERENCES identity_user(user_id)
);

CREATE INDEX identity_breadcrumb_user_observed
  ON identity_breadcrumb(user_id, observed_at);
CREATE INDEX identity_signin_history_user_attempted
  ON identity_signin_history(user_id, attempted_at);
