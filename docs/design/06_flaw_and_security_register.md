# Flaw and Security Register

| Item | Value |
|------|-------|
| Document set version | 0.2.0-design, 2026-11-27 |
| Nature | Assessment by the author (an AI assistant). Severity and likelihood are judgements, not measurements. RISK-01 to RISK-17 were written at design time; RISK-18 onward come from building and testing the first implementation. |
| Purpose | Give reviewers (people or agents) a ready list of known weak points, and a place to record **later** flaws and the version in which each was fixed |

## 1. Assets and trust assumptions

| Asset | Why it matters |
|-------|----------------|
| Holder name, account number | Direct identifiers; must never be stored in plaintext |
| Description text | Free text that can contain names, phones, tax numbers, account numbers |
| Hash keys and audit key | Whoever has database plus key can test guesses against hashes |
| User PII word list | May contain real names: sensitive configuration |
| Original workbook | Contains plaintext identifiers |
| Audit chain | Evidence of what was loaded and when |

## 2. Threat model (STRIDE)

| ID | Category | Threat | Main controls | Residual risk |
|----|----------|--------|---------------|---------------|
| TM-01 | Spoofing | A file placed in the inbox pretends to be a genuine statement | Heading and currency match, reconciliation warning, file hash recorded | A forged but well-formed file is accepted; provenance is outside this system |
| TM-02 | Tampering | Altering database rows or audit events after load | Append-only audit with chained HMAC, least-privilege role | Database administrator holding the audit key can rewrite the chain (RISK-08) |
| TM-03 | Tampering | User settings weaken security or change parsing | Allow-list, schema validation, settings digest per run | A permitted but wrong region or currency; mitigated by currency check and strict parsing (RISK-04) |
| TM-04 | Repudiation | Dispute over who ran what | Actor and event recorded for every run | Actor is an operating-system or service identity only |
| TM-05 | Information disclosure | PII in logs, summaries, errors | Field allow-list, code-only messages | A new log statement bypassing the allow-list: needs T-02 style tests |
| TM-06 | Information disclosure | Database copied together with key | Keys outside the database, per-environment keys | Key and data together reveal guessable identifiers (RISK-02) |
| TM-07 | Information disclosure | Plaintext original file left on disk | After-success rule, owner-only folders | Retention choice (RISK-01, D-04) |
| TM-08 | Denial of service | Zip bomb, huge sheet, catastrophic regex | Size, ratio, row and cell limits, regex checks | Residual regex risk (RISK-10) |
| TM-09 | Elevation of privilege | Malicious workbook exploits parser | Read-only mode, no macros or links, hardened XML, no evaluation | Parser vulnerabilities in dependencies are fixed only by upgrading (see `05_software_versions.md`) |
| TM-10 | Injection | SQL, formula or path injection through cell text | Parameterised SQL, formulas never evaluated, resolved inbox-only paths | Formula injection when a later stage exports text to a spreadsheet: neutralise there (RISK-16) |
| TM-11 | Supply chain | Malicious or vulnerable dependency | Few dependencies, hash-pinned lock, scanner | New releases need review before adoption |

## 3. Risk register

Severity: H high, M medium, L low (author's design-time judgement). Status: Open, Mitigated by design, Accepted, Fixed (with version).

| ID | Risk or design weakness | Sev | Mitigation in design | Status | Review prompt |
|----|-------------------------|-----|----------------------|--------|---------------|
| RISK-01 | Original workbook contains plaintext identifiers and stays on disk after processing or in quarantine | H | Delete or archive rule, owner-only folders, retention days (SEC-14) | Open (D-04) | Is the default for Dev (`keep`) acceptable for real data? |
| RISK-02 | Keyed hash of low-entropy identifiers: anyone with the database **and** the key can confirm guesses; rotating the key changes hashes so old and new data cannot be joined | H | Key outside database, per-environment keys, key id stored | Open (D-06) | Which rotation policy keeps joins working? Is re-extract from originals possible? |
| RISK-03 | PII token in descriptions is truncated (default 12 hex characters): collisions possible in very large data sets and equal values yield equal tokens (linkable) | M | Length configurable; domain-separated by category | Accepted | Is linkability of tokens acceptable? |
| RISK-04 | Wrong region, currency or locale chosen by the user causes silent mis-parsing (for example `1,234` read as 1.234 or 1234) | H | Strict locale patterns, precision check against currency exponent, file-currency comparison, per-profile supported lists | Mitigated by design | Are there formats where the file currency is absent so the check cannot fire? |
| RISK-05 | A keyed hash is pseudonymisation, not anonymisation; under EU GDPR such data can remain personal data; descriptions may still reveal people | H | Documented; redaction of detected PII; synthetic data in Dev and Testing | Open | Legal or data-protection review before real data is used |
| RISK-06 | Four configuration layers confuse operators; a user file might influence security keys | M | Allow-list per layer, unknown keys rejected, `settings show`, digest per run | Mitigated by design | Can any allowed key indirectly weaken a control? |
| RISK-07 | SQLite (dev) and PostgreSQL behave differently (types, constraint timing, triggers), so a defect appears only in Testing or later | M | Dialect isolated in one module, same CHECK constraints, Testing uses PostgreSQL in CI | Open | Is Postgres available in CI from the first release? |
| RISK-08 | Audit chain does not protect against someone holding both database write access and the audit key | M | Separate audit key, append-only privileges, recommended external anchoring | Open | Where is the latest hash anchored? |
| RISK-09 | Input format drift: the sample comes from a conversion (sheet title ends in `.xls`, file name mentions `csv`); other exports may be `.xls`, `.csv`, differ in layout or encoding | M | Profile-based layout, fail closed, quarantine with code | Open | Which formats must be supported next? |
| RISK-10 | Python `re` has no timeout; a harmful user regex could stall a run | M | Length limits, nested-quantifier heuristic, 256-character input cap, 50 ms test in separate process | Open | Consider a regular-expression engine with timeouts or linear-time guarantees |
| RISK-11 | Currency table or region packs go stale (new currencies, redenominations, changed identifier formats) | L | Table has a date and version; unknown codes rejected | Accepted | Who owns the review cadence? |
| RISK-12 | The optional diagnostic extension point might later send statement text to an AI service | M | Disabled by default, receives headings only (ADR-01) | Mitigated by design | Verify no code path passes row data to it |
| RISK-13 | **PII false negatives:** names and addresses in free text cannot be reliably found by patterns; only known words, header seeds and rules are caught | H | Header seeds, user word list, optional counterparty rule (disabled by default), findings reported | Open (D-03) | Is partial detection acceptable for the intended data classes? |
| RISK-14 | The user PII word list contains real names and is itself sensitive; leaking it leaks the same data the system protects | M | Owner-only permissions, outside version control (SEC-11) | Open | Should words be stored encrypted? |
| RISK-15 | Python cannot reliably wipe secrets from memory; a crash dump may contain keys and header seeds | L | Short-lived process, no debug dumps, no secrets in logs | Accepted | Are core dumps disabled in Staging and Production? |
| RISK-16 | Description text starting with `=`, `+`, `-` or `@` can become a spreadsheet formula when a later stage exports it | M | Stored as plain text; export stage must neutralise | Open (outside this system) | Record the requirement for the Transform and Load stages |
| RISK-17 | Reconciliation and period checks default to warnings, so inconsistent data can load | L | Configurable to reject | Accepted | Should Production reject instead of warn? |
| RISK-18 | `PT-PHONE` also matches company tax numbers beginning with 9 and similar nine-digit ids, so they are redacted although not personal | L | Accepted trade-off: missing a real phone number is worse | Accepted | Is over-redaction of nine-digit ids acceptable for budgeting use? |
| RISK-19 | PostgreSQL adapter and migrations were written without a driver or server and are untested | H | Marked untested in code, README and LLD section 11; Testing environment must run the full suite on PostgreSQL | Open | Run all tests against PostgreSQL before any Staging use |
| RISK-20 | No hash-pinned `requirements.lock` and no vulnerability scan yet (no network when built) | M | Declared dependencies are only `openpyxl` and `defusedxml` | Open | Generate the lock with hashes and run the scanner before release (SEC-15) |
| RISK-21 | Detection depends on rules: on the real template only two weak nine-digit flags were found, and one description starts with a transfer prefix. The counterparty-name rule is shipped disabled (D-03), so a name in that text would be stored readable unless the name is in the user word list | H | User word list, optional rule, findings counts in the summary | Open (D-03) | Decide D-03 for the real data before loading more statements |
| RISK-22 | A rejected or failed run before the audit key and database are available is not recorded in the audit table | L | Reported on stderr with a code | Accepted | Is stderr capture sufficient in Staging and Production? |
| RISK-23 | Weak long-digit detection can mistake merchant trip or order IDs for account-like PII | L | `BI-LONGDIGITS` only matches standalone digits, excluding word-, dot-, slash- and hyphen-adjacent strings; descriptions force-redact matches | Mitigated by design | Review future examples of standalone false positives |

## 4. Open decisions (need the user's answer)

| ID | Decision | Options | Author's default in the design |
|----|----------|---------|--------------------------------|
| D-01 | How to honour "same column headings": physical column names | (a) ASCII names plus heading map and view (as designed); (b) quoted original headings as column names; (c) NUMERIC columns showing decimals instead of minor units | (a); the view shows minor units |
| D-02 | Action for detected PII in the description | redact with token; flag only | always redact with token before persistence, regardless of global or per-rule flag-only settings |
| D-03 | Counterparty names after transfer prefixes | redact (rule enabled); keep (rule disabled) | disabled, because names are useful for budgeting but are PII |
| D-04 | What happens to the original workbook after success | keep; archive with retention; delete | keep in Dev, delete elsewhere |
| D-05 | Duplicate transactions across overlapping statements | handle in Extract; hand to Transform using the stored fingerprint | hand to Transform |
| D-06 | Hash key rotation | never rotate; rotate with re-extract; dual-key lookup | undecided: needs a decision before Production |

## 5. Flaw and fix log (append-only)

Use this table for anything found later: by a human, an agent review, a test, or a dependency advisory. Never delete rows; add a new row when status changes.

| Flaw ID | Date found | Found by (person, agent, tool) | Where (document and section, or code path) | Description | Sev | Type (design, code, dependency, configuration) | Fixed in (application version and dependency versions) | Verified by (test ID or review) | Status |
|---------|------------|--------------------------------|--------------------------------------------|-------------|-----|--------------------------------------------------|--------------------------------------------------------|----------------------------------|--------|
| F-000 | 2026-11-27 | author | `06` section 3 | Register created; risks RISK-01 to RISK-17 recorded above at design time | n/a | design | n/a | n/a | Baseline |
| F-001 | 2026-11-29 | User | `application/src/bse/privacy/rules.py`, `BI-LONGDIGITS` | Slash-delimited merchant trip identifier was matched as `ACCOUNT_LIKE` and tokenized in a transaction description | L | code | stand-alone numeric boundary refinement | PII scanner and pipeline regression tests | Fixed |
| F-002 | 2026-12-23 | User | `bse report generate` | A database with no bank transactions produced a report of zero totals without any warning | M | code | the command now stops and names the database | `test_budget` | Fixed |
| F-003 | 2026-12-23 | User | `period_sheet`, period tab heading | Heading kept the template's dates instead of the report's period | L | code | heading built from the selected transactions | `test_mapping` | Fixed |
| F-004 | 2026-12-25 | Claude | `period_sheet` | Template headings could remain beside the category columns | M | code | columns cleared before writing | `test_report_check` | Fixed |
| F-005 | 2026-12-25 | Claude | `report_workbook` | Transaction tab not rewritten when no vendor master was loaded | M | code | tab written regardless | `test_report_check` | Fixed |
| F-006 | 2026-12-25 | User | update delivery | An update archive built from an older base overwrote newer code | M | release | rebuilt on current `main` | full suite | Fixed |
| F-007 | 2026-12-25 | Gemini Helium (High) | `application/src/bse/privacy/scanner.py`, `application/src/bse/mapping.py` (`_stored`) | Re-scanning already redacted `[PII:<CAT>:<12-hex>]` tokens with `force_redact=True` during `mapping import` double-redacts tokens whose random hex substring matches `PT-PHONE` (e.g. `9\d{8}`) or `BI-LONGDIGITS` (e.g. `\d{9,}`), causing master-lookup mismatches and intermittent failures in `test_extract_report_correct_and_rerun` | M | existing tokens are skipped by the scanner | `test_redaction_tokens` | reproduced via direct `PiiScanner.scan` check and baseline integration run | Fixed |
| F-008 | 2026-12-26 | User | repository root | A personal notes file naming a bank statement and its date range was committed | L | review | removed from the current version; remains in Git history and release `dev-20261226-01` | - | Fixed |

## 6. Reviewer checklist (for people or agents)

1. For each SEC requirement in the SRS, find the module in the HLD and the algorithm in the LLD that implements it. Report any gap.
2. Try to break each trust boundary in the SAD (B1 to B4) with the inputs in LLD test T-11 and T-12.
3. Check every default in LLD section 3 for a safe failure direction (fail closed).
4. Look for any place where a secret, identifier or description text could reach a log, error, audit detail or summary.
5. Compare `05_software_versions.md` with what is deployed; run the scans in its section 6; record results in its section 7.
6. Add each finding to section 5 with the version in which it was fixed.
