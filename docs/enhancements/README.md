# Feature enhancements

Keep one row per item, with the seven columns in this order: `scripts/release.py` collates these tables into release
reports. IDs are never reused. **Status** is `Merged` (on `main`), `Not merged` or `Open`. Dates are when the work or
report was recorded. Refs are prompt numbers (`docs/prompts`), flaw register IDs or Git commits.

Improvements to existing features. New capabilities are in [features](../features/README.md).

## Proposed by the user

| ID | Date | Summary | Proposed by | Implemented by | Status | Ref |
|---|---|---|---|---|---|---|
| ENH-001 | 2026-11-29 | Always mask detected PII; user guide for PII rules | User | Copilot | Merged | P-019, P-024 |
| ENH-002 | 2026-11-29 | Configurable watcher polling | User | Copilot | Merged | P-021 |
| ENH-003 | 2026-12-17 | Identity error codes and bounded retries | User | Copilot | Merged | P-026 |
| ENH-004 | 2026-12-23 | Category columns driven by the database | User | Claude | Merged | P-039, P-041 |
| ENH-005 | 2026-12-23 | Collapsible monthly budget; report period heading | User | Claude | Merged | P-046, P-047 |
| ENH-006 | 2026-12-24 | Date range and run GUID in rejected file names | User | Claude | Merged | Git d3555b8 |
| ENH-007 | 2026-12-24 | Headings on every tab and report date range rules | User | Claude | Merged | Git 2a14038 |
| ENH-008 | 2026-12-25 | Better unit and integration test coverage | User | Gemini Helium (High) | Merged | P-057 |
| ENH-009 | 2026-12-25 | A comment on every test | User | Gemini Helium (High) | Merged | P-058 |
| ENH-010 | 2026-12-27 | Written hashing security policy, enforcement test and pull request check | User | Claude (Claude Sonnet 5.6) | Merged | P-067 |
| ENH-011 | 2026-12-28 | Step-by-step user manual with first-time setup and troubleshooting | User | Claude (Claude Sonnet 5.6) | Merged | P-069 |
| ENH-012 | 2026-12-27 |Enforce resource lifecycle and test quality gates Add resource cleanup rules to AGENTS.md and fail test runs on ResourceWarning. | Developer | Developer | Merged | Git 7c6c1f1 | 
| ENH-013 | 2026-12-28 | US and India region rules and sample layouts; debit/credit columns and Indian digit grouping | User | Claude (Claude Sonnet 5.6) | Merged | P-070 |
| ENH-014 | 2026-12-29 | Configuration files in YAML, with TOML still read and a converter | User | Claude (Claude Sonnet 5.6) | Merged | P-071 |


## Proposed by agents

| ID | Date | Summary | Proposed by | Implemented by | Status | Ref |
|---|---|---|---|---|---|---|
| ENH-101 | 2026-12-23 | Budget import keeps category edits unless `--replace` is given | Claude | Claude | Merged | P-042 |
| ENH-102 | 2026-12-22 | Bank text beginning with `=` is written as text, not a formula | Claude | Claude | Merged | P-037 |
| ENH-103 | 2026-12-25 | A report that fails verification is renamed `-FAILED.xlsx` | Claude (Claude Sonnet 5.6) | Claude (Claude Sonnet 5.6) | Merged | P-051 |
