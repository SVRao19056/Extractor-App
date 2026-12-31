# Prompt Record P-074: Stage 2 (MED-02) - Cryptographically Seeded Retry Jitter

Recorded on 2026-12-31.

- Fix Specification: [MED-02-csprng-retry-jitter.md](../fixes/MED-02-csprng-retry-jitter.md)

- Replace random.random() with secrets.SystemRandom().random() in application/src/bse/identity/errors.py.
- Add regression test in application/tests/test_identity_errors.py and verify lint and full test suite pass.
- Document the fix in [MED-02-csprng-retry-jitter.md](../fixes/MED-02-csprng-retry-jitter.md) and record the audit entry in [audit_log.md](../audit_trail/audit_log.md) (P-074).
