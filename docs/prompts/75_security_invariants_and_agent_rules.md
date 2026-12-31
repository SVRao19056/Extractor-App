# Prompt Record P-075: Add AST Security Invariant Tests, AGENTS.md Hygiene Rules, and Zero-Padded Backup Suffix Fix

Recorded on 2026-12-31.

- Fix Specifications: [MED-02-csprng-retry-jitter.md](../fixes/MED-02-csprng-retry-jitter.md), [BUG-01-backup-timestamp-collision.md](../fixes/BUG-01-backup-timestamp-collision.md)

- Add AST regression tests in `application/tests/test_security_invariants.py` blocking stdlib `random` imports and unvalidated f-string SQL table interpolation.
- Update `AGENTS.md` with Security & Cryptographic Hygiene Invariants rules.
- Update `application/src/bse/backup.py` (`-{attempt:03d}`) and [BUG-01-backup-timestamp-collision.md](../fixes/BUG-01-backup-timestamp-collision.md) so 10+ same-tick backups sort and prune in strict chronological ASCII order.
- Record audit entry 217 in [audit_log.md](../audit_trail/audit_log.md) (`P-075`).
