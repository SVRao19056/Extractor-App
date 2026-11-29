# Audit trail: bank-statement-etl

Append-only. Add new rows at the bottom; never rewrite earlier rows.
No PII or raw statement values are recorded here.

| # | Date (UTC) | Actor | Event | Detail | Ref |
|---|------------|-------|-------|--------|-----|
| 1 | 2026-11-27 | User | Prompt received | Extract-step ETL agent task, template workbook attached | P-001 |
| 2 | 2026-11-27 | Claude | Template inspected (read-only) | 1 sheet, range A1:E33. Header at row 9 with 5 columns: DATA MOV., DATA VALOR, DESCRIÇÃO, IMPORTÂNCIA, SALDO CONTABILÍSTICO. Data rows 10-33 (24 rows). | P-001 |
| 3 | 2026-11-27 | Claude | Finding: PII location | Rows 1-8 (statement header block) hold account holder name, account number and branch. These must be hashed or excluded. | P-001 |
| 4 | 2026-11-27 | Claude | Finding: data typing | IMPORTÂNCIA and SALDO CONTABILÍSTICO are text with comma decimals; both date columns are real dates. Loader must parse before storing. | P-001 |
| 5 | 2026-11-27 | Claude | Open decision | DESCRIÇÃO can contain counterparty names on transfers. Decide whether it counts as PII (hash or tokenise) or stays as-is. | P-001 |
| 6 | 2026-11-27 | User | Prompt received | Save prompts under `prompts`, keep audit trail under `audit_trail` | P-002 |
| 7 | 2026-11-27 | Claude | Files created | `prompts/` (README, P-001, P-002) and `audit_trail/audit_log.md` | P-002 |
| 8 | 2026-11-27 | User | Prompt amended | Constraints supplied: production-ready templates with security as the main concern; minimise AI token use in all environments (mock project). | P-001 |
| 9 | 2026-11-27 | Claude | File changed | `prompts/01_extract_agent_task.md` now holds the constraints verbatim; separate constraints section removed. `prompts/README.md` rule on amendments updated. | P-001 |
| 10 | 2026-11-27 | User | Prompt received | Description column need not be hashed but must be examined for PII using configured words and patterns; request for documentation set (SAD, HLD, LLD, SRS, diagrams) with software versions | P-003 |
| 11 | 2026-11-27 | User | Decision | Resolves open decision in row 5: description is not hashed; contents are scanned for PII. Recorded as amendment A-1 in P-001. | P-003 |
| 12 | 2026-11-27 | Claude | Verification | Template re-read (read-only): running balance reconciles for 23 of 23 consecutive row pairs; both date columns are date cells; max description length 30. Supports a reconciliation check. | P-003 |
| 13 | 2026-11-27 | Claude | Verification | Tool versions read from the dev sandbox (Python 3.12.3, SQLite 3.45.1, openpyxl 3.1.5, defusedxml 0.7.1, lxml 6.1.3, et_xmlfile 2.0.0, OpenSSL 3.0.13, Mermaid CLI 11.16.0, Node v22.23.5). Checksum algorithms checked with public example numbers. No advisory lookup (network disabled). | P-003 |
| 14 | 2026-11-27 | User | Prompt received | Source document currency and region to be user-configurable under user settings; template is Euro and Portugal | P-004 |
| 15 | 2026-11-27 | Claude | Decision (design) | Region, currency and layout profile become `[source]` user settings, resolved into one immutable source context; file currency is checked against the setting, never used to change it. Recorded as amendment A-2 in P-001. | P-004 |
| 16 | 2026-11-27 | Claude | File created | `documentation/` with index, SRS, SAD, HLD, LLD, software versions, flaw and security register; 12 Mermaid diagrams. | P-003, P-004 |
| 17 | 2026-11-27 | Claude | Verification | All 12 Mermaid diagrams rendered successfully with Mermaid CLI 11.16.0. | P-003 |
| 18 | 2026-11-27 | Claude | File changed | `prompts/03_...`, `prompts/04_...` added; `prompts/01_...` amended (A-1, A-2); `prompts/README.md` index updated. | P-003, P-004 |
| 19 | 2026-11-27 | Claude | Open decision | D-01 to D-06 recorded in `documentation/06_flaw_and_security_register.md` (column heading representation, PII action default, counterparty names, original file retention, cross-statement duplicates, key rotation). | P-003, P-004 |
| 20 | 2026-11-27 | User | Prompt received | "Yes": build the extract agent from the design | P-003, P-004 |
| 21 | 2026-11-27 | Claude | File created | `bse/` project: package `src/bse` (settings, context, reader, parsing, privacy, persistence, audit, pipeline, cli), settings per environment, profile `pt_montepio_v1`, region pack PT, currency table, SQLite and PostgreSQL migrations, user settings examples, README | P-001 to P-004 |
| 22 | 2026-11-27 | Claude | Verification | 63 unit and end-to-end tests with synthetic data: all passing. Covers money and date parsing, checksums, hashing, PII scanner, settings allow-list, region and currency checks, hostile workbooks, atomic load, duplicates, audit chain tampering. | P-001 to P-004 |
| 23 | 2026-11-27 | Claude | Verification | Real template run in a throw-away environment: dry run, load and re-run gave 24 rows, 1 statement, DUPLICATE on re-run, 0 warnings; holder name and account number absent from the database file; 2 weak nine-digit flags. Command-line smoke test passed (keys init, validate, migrate, extract, audit verify, wrong currency, missing key). No PII printed. | P-001 |
| 24 | 2026-11-27 | Claude | Finding | One description in the real template starts with a transfer prefix; the counterparty-name rule is off (D-03), so any name there would be stored readable. Recorded as RISK-21. | P-003 |
| 25 | 2026-11-27 | Claude | Finding | Fixed during build: ISO date formats were wrongly rejected by the `day_first` check; schema errors surfaced as write errors; control-character check rejected line breaks. Tests added for each. | P-001 |
| 26 | 2026-11-27 | Claude | File changed | `documentation/04_LLD.md` section 11 (status and 12 deviations), `01_SRS.md` AC-04 wording, `05_software_versions.md`, `06_flaw_and_security_register.md` (RISK-18 to RISK-22), `00_index.md` | P-001 to P-004 |
| 27 | 2026-11-27 | Claude | Open decision | PostgreSQL adapter untested (RISK-19); no hash-pinned lock file (RISK-20); D-01 to D-06 still need the user's answers | P-001 to P-004 |
| 28 | 2026-11-28 | User | Prompt received | PowerPoint overview: purpose, prompt format and score, artifact table, risk register in plain words | P-005 |
| 29 | 2026-11-28 | Claude | File created | `Bank_Statement_Extract_Agent_Overview.pptx` (6 slides). Prompt score 5.8/10 is Claude's own judgement. | P-005 |
| 30 | 2026-11-28 | User | Prompt received | Add up to 3 sales pitch pages first, for VP-level audience, with pictures | P-006 |
| 31 | 2026-11-28 | Claude | File changed | Deck now 9 slides: 3 pitch pages (executive summary, sales and audience, cost and payback) before the original 6. **All pitch figures are invented planning assumptions** (prices, customer counts, team cost), labelled as illustrative on each page; the model is internally consistent (payback about month 29). | P-006 |
| 32 | 2026-11-28 | Claude | Open decision | Finance to replace the assumed prices, customer numbers and costs with validated figures before the deck is shown as a real business case | P-006 |
| 33 | 2026-11-28 | User | Prompt received | Improve the overview deck: Product Owner introduction page (minimum text), subject on the summary page, describe the applet and budgeting app vision | P-007 |
| 34 | 2026-11-28 | Claude | File changed | Deck now 11 slides: new introduction page (slide 1), subject line added to executive summary, new applet roadmap page (Extract Applet now; Categorise, Currency, Income and Expenditure, Budget vs Actuals planned; orchestrated Budgeting App later). Only the Extract Applet exists (v0.1); the other applets and their names are proposals, and the revenue and cost model covers the Extract Applet only. | P-007 |
| 35 | 2026-11-28 | Claude | Finding | The product goal says the applet leverages agentic AI, while design decision ADR-01 and constraint C-04 keep AI out of the run-time data path. The deck states: agentic AI builds and orchestrates; each applet runs without AI tokens. Confirm this reading. | P-007 |
| 36 | 2026-11-28 | User | Prompt received | Highlight security from project inception (app, user PII, anti-hacking) and extensive per-app documentation for human security, risk and design reviews | P-008 |
| 37 | 2026-11-28 | Claude | File changed | Deck now 13 slides: new security-by-design page and review-pack page after the applet roadmap; CTO line of the executive summary revised. Claims on the security page match built and tested behaviour; least-privilege database role is designed but not yet provisioned, so it is not claimed. | P-008 |
| 38 | 2026-11-28 | Claude | Open decision | Security page lists work still to do before release: independent security review, PostgreSQL tests, dependency scan, legal review of privacy (RISK-05, RISK-19, RISK-20) | P-008 |
| 39 | 2026-11-28 | User | Prompt received | Export the deck to Google Drive with proposed presenter-only talking points | P-009 |
| 40 | 2026-11-28 | Claude | File changed | Speaker notes added to all 13 slides of the .pptx (visible only in presenter view). Notes repeat the deck's assumptions and open items; no new figures. | P-009 |
| 41 | 2026-11-28 | Claude | Finding | Correction: ten risks (not nine, as said earlier) are marked 'Yes' for a fix before production: RISK-01, 02, 05, 07, 13, 14, 16, 19, 20, 21. | P-009 |
| 42 | 2026-11-28 | Claude | Open decision | Google Drive export needs a Drive connector or a manual upload; no Drive access from this sandbox | P-009 |
| 43 | 2026-11-29 | Claude | File exported | Deck uploaded to the user's Google Drive and converted to Google Slides (My Drive root, title 'Bank Statement Extract Agent Overview'). Sharing not changed; file is private to the owner. Speaker notes after conversion not yet checked in Slides. | P-009 |
| 44 | 2026-11-29 | User | Prompt received | Connect to GitHub, create repository "Extraction App", push UI, application and database in separate folders as an application project, and create local developer test scripts | P-010 |
| 45 | 2026-11-29 | Claude | File created | Repository layout `Extraction-App/` (GitHub names cannot contain spaces): `application/` (the bse package, settings, tests), `database/` (migrations moved out of the package, roles template), `ui/` (placeholder, no UI exists yet), `docs/` (design set, prompts, audit trail), `scripts/` (devtool.py and shell wrappers). | P-010 |
| 46 | 2026-11-29 | Claude | File changed | Migrations are now read from `database/migrations/<dialect>` (override: `BSE_MIGRATIONS_DIR`), not from inside the Python package. All tests re-run after the move. | P-010 |
| 47 | 2026-11-29 | Claude | Finding | No UI exists. The `ui/` folder holds only a plan and security rules for a future local UI; nothing was invented. | P-010 |
| 48 | 2026-11-29 | Claude | Verification | In the new layout: 63 tests pass; `devtool.py smoke` passed (isolated home, keys, migration, dry run, load, duplicate, audit chain OK, no plaintext identifiers in the database file); `init`, `bse` passthrough, `reset`, `check` and the shell wrapper ran. `setup` (needs network) and bandit / pip-audit were not run. File modes of keys, settings and database were 600. | P-010 |
| 49 | 2026-11-29 | Claude | Verification | Temporary git copy: 74 files would be committed; no database, key, user settings or cache files tracked. Nothing has been pushed: no GitHub connection exists yet. | P-010 |
| 50 | 2026-11-29 | Claude | Finding | No GitHub connector was found in the connector directory (two searches) and the sandbox has no network, so the repository was **not created or pushed**. Publishing commands added to the repository README. | P-010 |
| 51 | 2026-11-29 | User | Prompt received | Set up a GitHub connector | P-011 |
| 52 | 2026-11-29 | Claude | Finding | Three directory searches found no GitHub connector; connector approval and sign-in must be done by the user in their own account | P-011 |
| 53 | 2026-11-29 | User | Prompt received | Asked for OAuth app registration details | P-012 |
| 54 | 2026-11-29 | Claude | Decision (advice) | Gave field values; warned that the client secret must not be pasted into chat and that the broad `repo` scope should be revoked after the push | P-012 |
| 55 | 2026-11-29 | User | Prompt received | Use a GitHub App instead (recommended by GitHub); repository `Extraction-App` now exists | P-013 |
| 56 | 2026-11-29 | Claude | Decision (advice) | Recommended a GitHub App limited to this account with Contents read and write only, no webhook, installed on the single repository. Unverified: whether Claude's connector accepts GitHub App user tokens. Fallback: fine-grained token limited to this repository. | P-013 |
| 57 | 2026-11-29 | User | Prompt received | Push all code and project artifacts to the created repository | P-014 |
| 58 | 2026-11-29 | Claude | Finding | Push not possible: no GitHub connector tools available and the sandbox cannot reach GitHub (DNS lookup failed). Nothing pushed. Manual commands supplied. | P-014 |
| 59 | 2026-11-29 | User | Prompt received | Provide all latest project files to download | P-015 |
| 60 | 2026-11-29 | Claude | File created | `Extraction-App_latest.zip`: the full repository folder plus the presentation under `docs/presentation/`. Unzipped copy ran the 63 tests. | P-015 |
| 61 | 2026-11-29 | User | Prompt received | Check out changes from GitHub remote `Extractor-App` into the local repo and fix the Pylance warning `Import "helpers" could not be resolved` (devtool.py) | P-016 |
| 62 | 2026-11-29 | Claude | Finding | Cause: `devtool.py` adds `application/tests` to `sys.path` at run time, so the editor's static analysis cannot find `helpers`. The code runs correctly; only the editor warns. | P-016 |
| 63 | 2026-11-29 | Claude | File changed | Added `pyrightconfig.json` (extraPaths `application/src`, `application/tests`) so Pylance resolves `helpers` and `bse`; comment added in `devtool.py`. Smoke test re-run: passed. Editor warning not re-checked (Pylance not available here). Implementation commit: `208e050`. | P-016 |
| 64 | 2026-11-29 | Claude | Finding | Cannot fetch or check out from GitHub: no connector tools and no network in the sandbox. The remote is named `Extractor-App`; earlier folder and docs say `Extraction-App`. | P-016 |
| 65 | 2026-11-29 | User | Prompt received | "update audit log with fix updates and the rational adopted to implement fixes" | P-017 |
| 66 | 2026-11-29 | Copilot | File changed | Windows test fixtures serialize paths with `Path.as_posix()` because backslashes in TOML basic strings can be parsed as escapes. Profile and PostgreSQL fixture reads/writes explicitly use UTF-8 to avoid locale-dependent Windows decoding. The symlink rejection test skips only Windows error 1314 (missing symlink privilege); unexpected errors still fail. Implemented in commit `2aced18`. | P-017 |
| 67 | 2026-11-29 | Copilot | Verification | `python scripts/devtool.py test`: 70 tests ran successfully, with 2 platform-specific skips. Verified with commit `2aced18`. | P-017 |
| 68 | 2026-11-29 | User | Prompt received | "Update the project read.me file with this commit structure under project conventions and remeber this comit structure for this project and other development projects" | P-018 |
| 69 | 2026-11-29 | Copilot | File changed | Added commit/audit linkage guidance to the root README and personal Copilot instructions for reuse across projects. Implementation commit and audit-row references must follow the two-commit sequence described in the README. Implementation commit: `8d2f89b`. | P-018 |

## Conventions
- Event types: Prompt received, Verification, File created, File changed, Decision, Finding, Open decision, Run.
- Every row references the prompt ID that triggered it.
- Code runs (once the agent exists) log: environment, input file name, rows read, rows written, hash algorithm and salt/key version. Never the data itself.
