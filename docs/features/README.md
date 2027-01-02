# New features

Keep one row per item, with the seven columns in this order: `scripts/release.py` collates these tables into release
reports. IDs are never reused. **Status** is `Merged` (on `main`), `Not merged` or `Open`. Dates are when the work or
report was recorded. Refs are prompt numbers (`docs/prompts`), flaw register IDs or Git commits.

## Proposed by the user

| ID | Date | Summary | Proposed by | Implemented by | Status | Ref |
|---|---|---|---|---|---|---|
| FEAT-001 | 2026-11-27 | Extract bank statements into a local database | User | Claude | Merged | P-001 |
| FEAT-002 | 2026-11-27 | PII scanning of descriptions; currency and region settings | User | Claude | Merged | P-003, P-004 |
| FEAT-003 | 2026-11-29 | Inbox watcher and duplicate detection | User | Copilot | Merged | P-020 |
| FEAT-004 | 2026-11-29 | Registration with multi-factor sign-in and a temporary sign-in page | User | Copilot | Merged | P-025, P-029 |
| FEAT-005 | 2026-12-19 | Monthly budget report; budget item and income maintenance | User | Copilot | Merged | P-035, P-036 |
| FEAT-006 | 2026-12-22 | Vendor/category master with unmatched items round trip | User | Claude | Merged | P-037 |
| FEAT-007 | 2026-12-22 | Transaction tab and category expense breakdown | User | Claude | Merged | P-037 |
| FEAT-008 | 2026-12-22 | Budget model with shared budget and currency conversion | User | Claude | Merged | P-038 |
| FEAT-009 | 2026-12-22 | Income Deposited | User | Claude | Merged | P-040 |
| FEAT-010 | 2026-12-23 | Category tree with add, rename, move and delete | User | Claude | Merged | P-042, P-043 |
| FEAT-011 | 2026-12-23 | Keyword rules and per-item budget sharing | User | Claude | Merged | P-044, P-045 |
| FEAT-012 | 2026-12-24 | Bank source hash and Original Transactions tab | User | Claude | Merged | Git 2a14038 |
| FEAT-013 | 2026-12-25 | Integration tests and Selenium browser tests | User | Claude (Claude Sonnet 5.6) | Merged | P-049 |
| FEAT-014 | 2026-12-25 | Report totals verified before success is reported | User | Claude (Claude Sonnet 5.6) | Merged | P-050, P-051 |
| FEAT-015 | 2026-12-25 | Database backup before data or schema changes | User | Claude (Claude Sonnet 5.6) | Merged | P-056 |
| FEAT-016 | 2026-12-25 | Keep a configurable number of database backups | User | Claude (Claude Sonnet 5.6) | Merged | P-059 |
| FEAT-017 | 2026-12-25 | Database backup after every merged pull request | User | Claude (Claude Sonnet 5.6) | Merged | P-059 |
| FEAT-018 | 2026-12-26 | Release records, release labels and collated release report | User | Claude (Claude Sonnet 5.6) | Merged | P-060 |
| FEAT-019 | 2026-12-26 | Budget version history; dated reports use the budget in effect, with a Budget History tab | User | Claude (Claude Sonnet 5.6) | Merged | P-062 |
| FEAT-020 | 2026-12-27 | Loading a statement asks for the bank name and checks it against user settings | User | Claude (Claude Sonnet 5.6) | Merged | P-065 |
| FEAT-021 | 2026-12-27 | An inbox folder for each bank; the folder gives the bank name | User | Claude (Claude Sonnet 5.6) | Merged | P-066 |
| FEAT-022 | 2026-12-27 | Statements rejected unless their account is registered to the bank; hourly intake limit | User | Claude (Claude Sonnet 5.6) | Merged | P-066 |
| FEAT-023 | 2026-12-27 | Budget update spreadsheet, with processed, errors and quarantine folders for update files | User | Claude (Claude Sonnet 5.6) | Merged | P-068 |
| FEAT-024 | 2026-12-27 | User manual, linked from the home page | User | Claude (Claude Sonnet 5.6) | Merged | P-068 |
| FEAT-025 | 2026-12-28 | Bank onboarding with per-bank vendor mapping and per-bank reports | User | Claude (Claude Sonnet 5.6) | Merged | P-070 |
| FEAT-026 | 2026-12-29 | A profile, currency and inbox folder for each bank account | User | Claude (Claude Sonnet 5.6) | Merged | P-071 |
| FEAT-027 | 2027-01-02 | Version-resilient identity provider port and fail-closed offline adapter | User | Copilot | Open | P-078 |

## Proposed by agents

| ID | Date | Summary | Proposed by | Implemented by | Status | Ref |
|---|---|---|---|---|---|---|
| FEAT-101 | 2026-12-22 | One command runner for PowerShell and Bash (`scripts/bse_local.py`) | Claude | Claude | Merged | P-040 |
