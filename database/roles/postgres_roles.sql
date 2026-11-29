-- UNTESTED TEMPLATE: review and adapt before use. Passwords come from the secret store, never from this file.
-- Run as a database administrator after the migrations have been applied by the migrator role.
CREATE ROLE bse_migrator LOGIN;   -- applies migrations only; set the password out of band
CREATE ROLE bse_app LOGIN;        -- the application role used at run time

GRANT USAGE ON SCHEMA public TO bse_app;
GRANT SELECT, INSERT ON ALL TABLES IN SCHEMA public TO bse_app;
GRANT UPDATE ON extract_run TO bse_app;                 -- the run record is updated when a run finishes
REVOKE UPDATE, DELETE ON audit_event FROM bse_app;      -- audit trail is append-only (also enforced by a trigger)
