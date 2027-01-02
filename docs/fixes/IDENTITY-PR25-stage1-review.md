# Fix Report: Identity Stage 1 Code Review (`PR #25`)

## Traceability

- Pull request: [PR #25](https://github.com/SVRao19056/Extractor-App/pull/25)
- Audit entry: [audit entry 220](../audit_trail/audit_log.md)
- Prompt entry: P-078, requested in the Stage 1 identity implementation prompt
- Follow-on review prompt: P-079, recorded for PR-only delivery and subsequent merge sequencing
- Feature record: [FEAT-027](../features/README.md)

## Review Findings and Fixes

### 1. OfflineLocalAdapter context-manager lifecycle

**Recommendation:** Add `__enter__` and `__exit__` because `OfflineLocalAdapter` owns lifecycle
state and implements `.close()`.

**Fix:** `OfflineLocalAdapter` now returns itself from `__enter__` and deterministically calls
`close()` from `__exit__`. Unit coverage verifies entry, exit, and idempotent closure.

**Files:** `application/src/bse/identity/ports.py`,
`application/tests/test_identity_ports.py`.

### 2. Domain-separated HMAC-SHA384 helpers

**Recommendation:** Add cryptography-backed HMAC-SHA384 helpers for PII and breadcrumb hashing;
do not rely on the existing SHA-256 `keyed_hash()` helper.

**Fix:** Added `keyed_hash_sha384(value, key, domain)`, using
`cryptography.hazmat.primitives.hmac.HMAC` with SHA-384 and a domain-separated framing. The helper
rejects keys shorter than 32 bytes and empty domains. Tests verify deterministic output, separation
across domains, and invalid-input rejection.

**Files:** `application/src/bse/identity/crypto.py`,
`application/tests/test_identity.py`.

### 3. Identity database migrations

**Recommendation:** Add SQLite and PostgreSQL migrations for the Stage 1 identity persistence
tables and state.

**Fix:** Added migration `0017_identity_stage1.sql` for both dialects. It creates
`identity_user`, `identity_breadcrumb`, `identity_signin_history`, and `identity_update_state`,
including indexes and referential constraints. All stored values are opaque hashes or structured
JSON containing no raw PII.

**Files:** `database/migrations/sqlite/0017_identity_stage1.sql`,
`database/migrations/postgres/0017_identity_stage1.sql`.

### 4. Test suite and coverage

**Recommendation:** Commit and pass unit/integration lifecycle tests and the strict resource
tracing gate with at least 95% line and branch coverage.

**Fix:** Added an ephemeral SQLite migration integration test that opens, migrates, inspects,
commits, and closes the database. Focused identity tests pass, and identity branch coverage is
96.26%, above the 95% gate.

**Files:** `application/integration_tests/test_identity_migrations.py`,
`application/tests/test_identity_ports.py`, `application/tests/test_identity.py`.

### 5. No-magic-constants review

**Recommendation:** Replace the audit chain's magic `0 * 64` genesis hash and every unexplained
constant with named constants having purpose comments.

**Fix:** Added `HASH_HEX_WIDTH`, `GENESIS_CHAIN_HASH`, and `MICROSECOND_PRECISION` in
`application/src/bse/identity/audit.py`. Repository governance now requires named constants,
purpose comments at module scope, and a dedicated constants module for values shared across
modules.

**Files:** `application/src/bse/identity/audit.py`, `AGENTS.md`.

## Validation

- Focused unit and integration tests: 33 passed.
- Identity branch coverage: 96.26%.
- Ruff lint and formatting: passed.
- Ephemeral SQLite migration lifecycle: passed.
- No direct push to `main`; changes were delivered through PR #25 from a dedicated feature branch.

## PR Description Requirement

The PR description explicitly identifies whether database migrations are included. This report
references PR #25, audit entry 220, and P-078/P-079 for traceability.

The PR title must include `[P-078]` (and `[P-079]` only if P-079 is a direct requested change).
The PR description must explicitly reference audit entries 220 and 222 and link P-078/P-079.
