# UI

**Not built yet.** This folder reserves the place for a future user interface. Nothing here is executable.

## Planned scope (to confirm with the product owner)
- Choose region, currency and layout profile (the `[source]` user settings).
- Drop a statement file and see the run summary (counts and codes only).
- Manage the PII words and patterns file.
- Later: Income and Expenditure views by week, month, quarter and year.

## Identity development test structure

`dev_identity_test.html` is a development-only, non-executable test contract for registration,
read-only IP-derived profile confirmation, MFA and lockout flows, sensitive-operation
reauthentication, and safe audit/failure output. It must not be deployed with production routes,
secrets, or real identity data.

## Security rules for any UI (from the design set)
- Runs locally or behind authentication; never exposes the database or keys.
- Never displays or logs raw cell values, names, account numbers or hashes.
- File upload goes to the inbox folder only and passes the same input guard as the command line.
- No inline secrets; strict content security policy; no third-party scripts without review.
- Every UI action that changes settings is audited.
