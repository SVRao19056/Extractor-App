# Defects

Keep one row per item, with the seven columns in this order: `scripts/release.py` collates these tables into release
reports. IDs are never reused. **Status** is `Merged` (on `main`), `Not merged` or `Open`. Dates are when the work or
report was recorded. Refs are prompt numbers (`docs/prompts`), flaw register IDs or Git commits.

Security detail stays in the [flaw register](../design/06_flaw_and_security_register.md).

## Reported by the user

| ID | Date | Summary | Reported by | Fixed by | Status | Ref |
|---|---|---|---|---|---|---|
| DEF-001 | 2026-11-29 | Trip identifier in a description was masked as an account number | User | Copilot | Merged | P-022, F-001 |
| DEF-002 | 2026-12-17 | Legacy XLS files in the inbox were silently ignored | User | Copilot | Merged | P-027 |
| DEF-003 | 2026-12-17 | Processed and error folders did not keep original file names | User | Copilot | Merged | P-028 |
| DEF-004 | 2026-12-22 | Report lost vendor, category and unmatched columns | User | Claude | Merged | P-037 |
| DEF-005 | 2026-12-22 | Health budget shown as zero | User | Claude | Merged | P-038 |
| DEF-006 | 2026-12-23 | Columns that are not major categories were shown | User | Claude | Merged | P-040, P-041 |
| DEF-007 | 2026-12-23 | Summary table did not follow category changes | User | Claude | Merged | P-042 |
| DEF-008 | 2026-12-23 | Monthly budget listed every item and kept growing | User | Claude | Merged | P-043, P-046 |
| DEF-009 | 2026-12-23 | Zero totals and missing month without any warning | User | Claude | Merged | P-046, F-002 |
| DEF-010 | 2026-12-23 | Period heading kept the old dates | User | Claude | Merged | P-047, F-003 |
| DEF-011 | 2026-12-23 | Bash install instructions did not work on Windows | User | Claude | Merged | P-040 |
| DEF-012 | 2026-12-24 | Defects found in manual testing of the report | User | Claude | Merged | Git 2a14038 |
| DEF-013 | 2026-12-25 | An update archive overwrote newer code and broke a test | User | Claude (Claude Sonnet 5.6) | Merged | P-052, F-006 |
| DEF-014 | 2026-12-26 | Personal notes with a statement file name, and a coverage data file, were in the repository | User | Claude (Claude Sonnet 5.6) | Merged | P-061 |
| DEF-015 | 2026-12-26 | Report's Conversion Ranges tab showed the unmatched, ignore list and note columns | User | Claude (Claude Sonnet 5.6) | Merged | P-063 |
| DEF-016 | 2026-12-26 | Original Transactions showed the source as Not set; a bank name appeared in the checked-in example and report code | User | Claude (Claude Sonnet 5.6) | Merged | P-064 |
| DEF-017 | 2026-12-27 | Project file said libraries were locked in `requirements.lock`, but the file was missing | User | Claude (Claude Sonnet 5.6) | Merged | P-067 |
| DEF-018 | 2026-12-27 | Email and SMS sign-in codes were hashed without a key | User | Claude (Claude Sonnet 5.6) | Merged | P-067 |
| DEF-019 | 2026-12-27 | Region, currency and layout profile could not differ between banks | User | Claude (Claude Sonnet 5.6) | Merged | P-068 |
| DEF-020 | 2026-12-28 | The quality gate script left its own pipe open and printed a ResourceWarning | Claude (Claude Sonnet 5.6) | Claude (Claude Sonnet 5.6) | Merged | P-070 |

## Detected by agents

| ID | Date | Summary | Reported by | Fixed by | Status | Ref |
|---|---|---|---|---|---|---|
| DEF-101 | 2026-12-24 | Four bugs found by hardening tests (single-date reports, long file names, report reuse) | Not stated | Not stated | Merged | Git bdb480e |
| DEF-102 | 2026-12-25 | Old template headings could stay beside category columns | Claude (Claude Sonnet 5.6) | Claude (Claude Sonnet 5.6) | Merged | F-004 |
| DEF-103 | 2026-12-25 | Transaction tab not rewritten without a vendor master | Claude (Claude Sonnet 5.6) | Claude (Claude Sonnet 5.6) | Merged | F-005 |
| DEF-104 | 2026-12-25 | Re-scanning masked text can mask it again and break vendor matching | Gemini Helium (High) | Claude (Claude Sonnet 5.6) | Merged | F-007 |
