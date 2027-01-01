# Prompt P-076 — User Manual Organization, Agent Rules, and Monotonic Backup Sequence

- **Prompt ID:** P-076
- **Date:** 2027-01-01
- **Audit Entry:** 218

## Summary of Request
1. Organize the user manual into a dedicated `docs/user_manual/` folder (`user_manual_home.md` with an ordered execution index, `user-manual.md`, and `user-settings-recommendations.md`) and update links in root `README.md` and `application/README.md`.
2. Add external settings storage rules and no-magic-literals constant naming conventions to `AGENTS.md`.
3. Fix recurring Windows same-tick backup filename ordering in `application/src/bse/backup.py` by replacing the `attempt` tie-breaker with a monotonic 6-digit sequence counter (`-{seq:06d}`).
4. Update `application/tests/test_intake.py` for the new manual paths and make `application/tests/test_units.py` non-blocking (`ask_bank` default Enter) while cycling through all configured banks.

## Outcome
- Created `docs/user_manual/user_manual_home.md`, `docs/user_manual/user-settings-recommendations.md`, and moved `docs/README.md` to `docs/user_manual/user-manual.md`.
- Updated links in `README.md`, `application/README.md`, and `application/tests/test_intake.py`.
- Updated `AGENTS.md`, `application/src/bse/backup.py`, and `application/tests/test_units.py`.
- Verified locally on Windows (`.venv`): full check suite passed (`290` tests, `2` skipped).
