# Software Requirements Specification (SRS)

| Item | Value |
|------|-------|
| Document | SRS for the Bank Statement Extract Agent (`bse`) |
| Version | 0.3.0-design, 2026-12-19 |
| Sources | Prompts P-001 (with amendments A-1, A-2), P-002, P-003, P-004, P-035 |

## 1. Purpose and scope

### 1.1 Purpose
Define **what** the system must do before design. The system performs the **Extract** step of an ETL process for a bank statement spreadsheet and stores the result in a database.

### 1.2 In scope
- Read one statement workbook that follows a configured layout (the current template: Portuguese retail account export, header block in rows 1 to 8, table header in row 9).
- Extract the header block (statement dates, balances, account identifiers) and every transaction row.
- Hash personally identifiable information (PII) with a keyed one-way hash.
- Scan the free-text description column for PII and redact every detected span with a token before persistence.
- Interpret numbers, dates and currency according to the **source region and currency chosen by the user**.
- Load into a local database for development, with settings that move the same code to Dev, Testing, Staging and Production.
- Keep a tamper-evident runtime audit trail.
- Prepare a period transaction report and monthly budget view in a Google Sheets/Google Drive workbook modelled on the supplied budget workbook.

### 1.3 Out of scope
Currency conversion, user-interface implementation outside reporting output, scheduling implementation, PDF or CSV or legacy `.xls` input (see RISK-09), and any use of an AI model on statement data.
The SRS's earlier Extract-only boundary is amended for P-035: categorisation and reporting output are now in scope, subject to the reporting requirements below.

## 2. Users, actors and assumptions

| Actor | Description |
|-------|-------------|
| Operator | Runs an extract on a statement file |
| Settings owner | Sets region, currency, layout profile and PII rules (may be the same person as the operator) |
| Reviewer | Human or agent reading documentation, logs and audit trail; read-only |
| Orchestrator | Scheduler or agent runtime that invokes the tool non-interactively; deterministic, no LLM needed |
| Secret store | Supplies hash keys outside the code and database |

### 2.1 Constraints taken from the prompts
| ID | Constraint | Source |
|----|------------|--------|
| C-01 | Local database for development only; same code configurable for Dev, Testing, Staging, Production | P-001 |
| C-02 | Keep the same column headings as the template | P-001 |
| C-03 | Production-ready templates, security is the main concern | P-001 constraints |
| C-04 | Minimise AI token use in all environments (mock project) | P-001 constraints |
| C-05 | Description column is not hashed but its contents are examined for PII using built-in detection plus words and patterns from a configuration file | A-1 |
| C-06 | Source currency and region are user-configurable under user settings; current template is Euro and Portugal | A-2 |

### 2.2 Assumptions
| ID | Assumption | If wrong |
|----|------------|----------|
| A-01 | Input is `.xlsx` with one relevant sheet (the first) | Reject with `E-FILE-FORMAT` |
| A-02 | One statement covers one account and one currency | Reject on currency mismatch |
| A-03 | Statement rows are in date order (ascending in the template) | Profile `row_order` setting |
| A-04 | Real statements are never loaded in Dev or Testing; synthetic files are used there | Policy, see SEC-12 |

## 3. Requirements

Priority uses MoSCoW (M must, S should, C could). Verification: T test, I inspection, D demonstration.

### 3.1 Functional requirements

| ID | Requirement | Pri | Source | Ver |
|----|-------------|-----|--------|-----|
| FR-01 | The system shall accept one `.xlsx` statement file from the configured inbox folder only. | M | P-001 | T |
| FR-02 | The system shall load the active **source settings** (region, currency, layout profile) from the user settings and refuse to run if they are missing, unknown or inconsistent. | M | A-2 | T |
| FR-03 | The system shall find the table header at the row defined by the active profile (row 9 for the template) and verify the headings match the profile exactly after normalisation (Unicode NFC, trimmed, case-folded). | M | P-001 | T |
| FR-04 | The system shall extract every row from the row after the header to the last row containing data, ignoring fully empty trailing rows, and shall reject a file with an empty row between data rows. | M | P-001 | T |
| FR-05 | The system shall retain the source column headings: stored as a heading map per profile and exposed by a database view for the shipped profile. | M | P-001 | I |
| FR-06 | The system shall extract the header block (rows above the table: branch, product, currency, account number, holder name, period, query date and time, six balances) into a statement record. | M | P-001 | T |
| FR-07 | The system shall store **no plaintext PII** from the header block: holder name and account number are stored only as keyed one-way hashes. | M | P-001 | T |
| FR-08 | The system shall scan each description and header-block free-text field for PII using (a) built-in detectors, (b) the region pack for the active region, (c) values seeded from the header block, and (d) words and patterns in the user rules file. Every detected description span shall be replaced by a token before persistence, regardless of global or per-rule flag-only settings; header-block free-text fields use the configured action. | M | A-1 | T |
| FR-09 | The system shall parse numbers and dates according to the locale rules of the active profile, strictly (a value that does not match the locale pattern is rejected, never guessed). | M | A-2 | T |
| FR-10 | The system shall compare the currency stated in the file (template cell labelled `Moeda`) with the configured currency and reject the file on mismatch. No conversion is performed. | M | A-2 | T |
| FR-11 | The system shall store monetary amounts as integers in the currency's minor unit (exponent from the ISO 4217 table), never as floating point. | M | A-2, C-03 | T |
| FR-12 | The system shall run validations: header match, cell types, running-balance reconciliation, movement dates within the statement period. Reconciliation and period checks are warnings by default and can be set to reject. | S | P-001 | T |
| FR-13 | The system shall compare the multiset of transaction-row fingerprints for the same account, period and currency; an exact match shall be skipped as DUPLICATE, while changed data shall be stored as a new statement revision. | M | P-020 | T |
| FR-14 | The system shall select behaviour for Dev, Testing, Staging and Production solely through configuration layers; no environment name is tested in business logic. | M | P-001 | I |
| FR-15 | The system shall write a run record and append-only audit events (tamper-evident chain) for every run, including rejected and failed runs. | M | P-002, C-03 | T |
| FR-16 | The system shall load a statement atomically: all rows and findings or none. In watcher mode, SUCCESS and NO_ACTION files shall move to the processed folder and FAILURE files to the errors folder with a reason code; one-file CLI rejections retain quarantine handling. | M | P-020 | T |
| FR-17 | The system shall let the settings owner change region, currency, profile and PII rules only through the user settings and rules files, validated against a schema; every change is detected and audited at next run (digest of effective settings). | M | A-1, A-2 | T |
| FR-18 | The system shall print a run summary (counts, warnings, codes) that contains no PII and no raw cell values. | S | C-03 | T |
| FR-19 | The system shall offer a dry-run mode that parses, validates and scans but writes nothing except the audit event. | S | C-03 | D |
| FR-20 | The system shall not call any AI model while processing statement data. An optional diagnostic extension may exist but is disabled by default and receives no row data. | M | C-04 | I |
| FR-21 | The system shall provide a foreground inbox watcher that accepts `.xlsx` files only after two consecutive unchanged size/modified-time scans, processes files sequentially, and supports graceful stop with Ctrl+C. | M | P-020 | T |
| FR-22 | The system shall expose each import's PII-scrubbed file name, outcome (SUCCESS, NO_ACTION, FAILURE), and rows added in persistent run history. | M | P-020 | T |
| FR-23 | The system shall prepare one Google Sheets/Google Drive monthly/period report for a selected statement period, using the supplied workbook as the visual and information baseline. | M | P-035 | T |
| FR-24 | The report shall provide an import-control area containing the source spreadsheet/workbook URL or identifier, period tab name, month spent label and budget remaining label. | M | P-035 | T |
| FR-25 | For each reporting period, the report shall show source transaction date/value date, description, vendor, category, source amount, converted positive amount where applicable, running balance, selected category breakdown, and comments. | M | P-035 | T |
| FR-26 | The report shall provide period income/deposit totals and expense totals by configured major category (including, when configured, Utility, Mortgage, Health, Transport, Grocery, Shared Expense, Restaurant, Lucy Expense and Satin Expense) without disclosing PII in export/audit output. | M | P-035 | T |
| FR-27 | The report shall show, for each budget category, monthly budget, period spent, period budget remaining, yearly budget when applicable, and prorated/daily budget when applicable. | M | P-035 | T |
| FR-28 | The report shall preserve period-specific and shared budget controls and shall calculate shared/household contributions separately from person-specific expenses and deposits. | M | P-035 | T |
| FR-29 | The report shall distinguish normal transactions, deposit/credit entries, adjustments, ignored entries and unmatched/uncategorised transactions. | M | P-035 | T |
| FR-30 | The report shall support a controlled mapping table for transaction-description patterns, vendor names, fallback vendor/category values and an ignore list; unmatched items shall remain visible and shall not be silently categorised. | M | P-035 | T |
| FR-31 | The report shall calculate adjustments and each party's share or amount due from explicit adjustment rows and shall surface an auditable adjustment-description/amount/due-to breakdown. | M | P-035 | T |
| FR-32 | The report shall reconcile period beginning balance, credits/deposits, expenses and running balance, and shall flag differences or missing source values rather than silently substituting values. | M | P-035 | T |
| FR-33 | The report shall support one period/tab per reporting period and a rolling summary tab that totals current-month and past-period expenditure and budget figures. | M | P-035 | T |
| FR-34 | The report shall be exportable to Google Sheets/Google Drive in spreadsheet format and shall retain formulas or equivalent calculated values, labels and tab structure sufficiently to be reviewable in Sheets. | M | P-035 | D |
| FR-35 | The report shall use source-currency values and configured regional locale rules; no currency conversion shall occur unless a separate, identified requirement is approved. | M | P-035 | T |
| FR-36 | The system shall maintain budget items and budget income entries associated with persisted major/minor categories. | M | P-036 | T |
| FR-37 | Budget items shall support description, major category, minor category, payment frequency, amount per frequency, currency and active state; operators shall be able to add, change and delete entries. | M | P-036 | T |
| FR-38 | Monthly budget, monthly income/expenditure and rolling year-to-date income/expenditure reports shall reference active persisted budget items and income entries and shall apply payment-frequency normalization. | M | P-036 | T |

### 3.2 What changes with source region and currency (FR-02, FR-09, FR-10, FR-11)

| Aspect | Driven by | Template value (Portugal, EUR) |
|--------|-----------|--------------------------------|
| Currency code and minor-unit exponent | `source.currency` + currency table | EUR, exponent 2 |
| Decimal and thousands separators, negative style | profile locale (default from region) | decimal `,` thousands `.` or space |
| Date formats and day-month order | profile locale | `YYYY-MM-DD`, then `DD-MM-YYYY`, `DD/MM/YYYY` |
| Time zone for the query timestamp | profile locale | Europe/Lisbon |
| Column headings and header-block labels (language) | profile | Portuguese headings, see section 5 |
| Header row, layout, row order | profile | row 9, ascending |
| Region PII patterns (national tax number, bank account formats, phone, postcode) | region pack | Portuguese pack |
| Allowed currency list for the region (warning if unusual) | region pack | EUR |

### 3.3 Non-functional requirements

| ID | Requirement | Pri | Ver |
|----|-------------|-----|-----|
| NFR-01 | Portability: identical code and schema logic for SQLite (development) and PostgreSQL (other environments); dialect differences isolated in one persistence module. | M | I |
| NFR-02 | Minimal dependencies: standard library plus only libraries that are needed to read `.xlsx` and to reach PostgreSQL; every dependency is pinned and listed in `05_software_versions.md`. | M | I |
| NFR-03 | Token economy: zero AI tokens used at run time; any development-time AI assistance is outside the deployed system. | M | I |
| NFR-04 | Performance target (unmeasured, to be confirmed): 10,000 rows in 30 seconds on a developer machine. | S | T |
| NFR-05 | Testability: pure functions for parsing, hashing and scanning; fixtures are synthetic. | M | I |
| NFR-06 | Observability: structured logs using a field allow-list; log level per environment. | M | I |
| NFR-07 | Maintainability: documentation set kept in step with code; flaws and fixes logged in the register. | M | I |
| NFR-08 | Reproducibility: each run stores the application version, profile version, hash key id and a digest of effective non-secret settings. | M | T |
| NFR-09 | Watcher polling frequency shall be configurable per environment; the local development default is five seconds. | S | P-021 | T |

### 3.4 Security requirements

The hashing rules all code must follow are in the [security policy](../security_policy.md).

| ID | Requirement | Pri | Ver |
|----|-------------|-----|-----|
| SEC-01 | PII hashing uses HMAC-SHA-256 with a secret key held outside code and database; domain-separated per field; the key id is stored with the hash. | M | T |
| SEC-02 | No default or hard-coded key. In every environment the run fails if the key is missing or shorter than 32 bytes. | M | T |
| SEC-03 | Hash keys differ per environment so hashes cannot be joined across environments. | M | I |
| SEC-04 | Input workbooks are treated as untrusted: size, row and sheet limits; no macros (`.xlsm` rejected); no external links; formulas are not evaluated; XML parsing hardened. | M | T |
| SEC-05 | Only files inside the configured inbox (after resolving symlinks and `..`) may be read. | M | T |
| SEC-06 | All database access uses parameterised statements; identifiers never come from input or settings. | M | T, I |
| SEC-07 | The application database role has the minimum privileges: insert and select; no update or delete on the audit table; no DDL (migrations use a separate role). | M | I |
| SEC-08 | Database connections outside development use TLS with certificate verification. | M | I |
| SEC-09 | Logs, summaries, audit details and error messages never contain cell values, hashes of identifiers, or PII (field allow-list). | M | T |
| SEC-10 | User settings can only change keys on an allow-list; they cannot disable hashing, raise limits, change database or key settings. Unknown keys are an error. | M | T |
| SEC-11 | The PII rules file and any file holding real words (names) is itself sensitive: owner-only permissions, excluded from version control. | M | I |
| SEC-12 | Real statements are loaded only in Staging and Production; Dev and Testing use synthetic files. | M | I |
| SEC-13 | User-supplied regular expressions are length-limited and checked for catastrophic patterns; description length is capped. | M | T |
| SEC-14 | Original workbooks (plaintext PII) are deleted or archived under a retention rule after processing; quarantine folder is owner-only. | M | I |
| SEC-15 | Dependencies are pinned with hashes and scanned for known vulnerabilities before release. | M | I |

## 4. Diagrams

### 4.1 Use case diagram
```mermaid
flowchart LR
    Op(["Operator"])
    Own(["Settings owner"])
    Rev(["Reviewer: human or agent"])
    Orc(["Orchestrator"])
    subgraph SYS["Bank Statement Extract Agent"]
        UC1("UC-01 Run extract on a statement file")
        UC2("UC-02 Run dry-run validation")
        UC3("UC-03 Set source region and currency")
        UC4("UC-04 Select statement layout profile")
        UC5("UC-05 Maintain PII words and patterns")
        UC6("UC-06 Review run summary")
        UC7("UC-07 Inspect audit trail")
        UC8("UC-08 Handle quarantined file")
    end
    Op --> UC1
    Op --> UC2
    Op --> UC8
    Orc --> UC1
    Own --> UC3
    Own --> UC4
    Own --> UC5
    Rev --> UC6
    Rev --> UC7
    UC1 -.->|"includes"| UC3
    UC1 -.->|"includes"| UC4
    UC1 -.->|"includes"| UC5
```

| UC | Goal | Main flow summary | Requirements |
|----|------|-------------------|--------------|
| UC-01 | Load one statement | Validate settings, accept file, parse, validate, scan PII, load atomically, audit | FR-01 to FR-16 |
| UC-02 | Check a file without loading | Same as UC-01 without the database write | FR-19 |
| UC-03 | Choose region and currency | Edit `[source]` in user settings, validated at next run | FR-02, FR-10, FR-17 |
| UC-04 | Choose layout profile | Set profile id; profile must support region and currency | FR-02, FR-03 |
| UC-05 | Add words and patterns | Edit the user PII rules file | FR-08, FR-17 |
| UC-06 | Read run result | Summary with counts and codes | FR-18 |
| UC-07 | Verify audit chain | Recompute chain, report first break | FR-15 |
| UC-08 | Deal with a rejected file | Read reason code, fix settings or profile, retry | FR-16 |

### 4.2 Level-0 data flow diagram (context)
```mermaid
flowchart LR
    BANK["External entity: statement file provider"]
    USR["External entity: operator and settings owner"]
    SEC["External entity: secret store"]
    NEXT["External entity: downstream Transform stage"]
    P0(("0 Extract bank statement"))
    D1[("D1 Environment database")]
    BANK -->|"statement workbook xlsx"| P0
    USR -->|"user settings and PII rules"| P0
    SEC -->|"hash keys"| P0
    P0 -->|"statements transactions findings audit"| D1
    P0 -->|"run summary without PII"| USR
    D1 -->|"hashed and scrubbed data"| NEXT
```

## 5. Data requirements: template (Portugal, EUR)

### 5.1 Header block (rows 1 to 8, label row followed by value row)

| Rows | Source label (Portuguese) | Canonical field | Type | PII class | Handling |
|------|---------------------------|-----------------|------|-----------|----------|
| 1-2 | Balcão | branch_name | text | low | stored, scanned |
| 1-2 | Produto da conta | product_name | text | none | stored, scanned |
| 1-2 | Moeda | currency_code | ISO 4217 | none | must equal configured currency |
| 1-2 | Nª Conta | account_number | text | **direct identifier** | HMAC hash only |
| 3-4 | Nome 1º Titular | holder_name | text | **direct identifier** | HMAC hash only; also seeds the description scanner |
| 3-4 | Movimentos | period_from, period_to | text pattern | none | parsed to two dates |
| 3-4 | Data/hora Consulta | queried_at | datetime | none | stored with source time zone |
| 5-6 | Saldo Contabilístico | ledger_balance | money text | financial | minor units |
| 5-6 | Saldo Descob. Autorizado | overdraft_limit | money text | financial | minor units |
| 5-6 | Saldo Indisponível | unavailable_balance | money text | financial | minor units |
| 5-6 | Saldo Cativo | reserved_balance | money text | financial | minor units |
| 7-8 | Saldo Autorizado | authorised_balance | money text | financial | minor units |
| 7-8 | Saldo Disponível | available_balance | money text | financial | minor units |

### 5.2 Transaction table (header row 9, data from row 10)

| Source heading (kept) | Canonical field | Source cell type | Stored as | PII class | Handling |
|-----------------------|-----------------|------------------|-----------|-----------|----------|
| DATA MOV. | movement_date | date | DATE | none | as is |
| DATA VALOR | value_date | date | DATE | none | as is |
| DESCRIÇÃO | description | text | TEXT | **may contain PII** | scanned, all detected spans replaced by token before persistence |
| IMPORTÂNCIA | amount | text with decimal comma | INTEGER minor units | financial | strict locale parse |
| SALDO CONTABILÍSTICO | ledger_balance | text with decimal comma | INTEGER minor units | financial | strict locale parse |

### 5.3 Observed facts about the template (verified 2026-11-27 on the sample file)
- One sheet; range A1:E33; table header at row 9; 24 data rows (rows 10 to 33); no empty rows inside the data.
- Both date columns are real date cells; both money columns are **text** using a decimal comma.
- Movement dates ascend; value date is never later than movement date.
- Running balance reconciles for all 23 consecutive row pairs (balance equals previous balance plus amount).
- Longest description is 30 characters.
- The sheet title ends in `.xls`, and the file name contains `csv`: the data probably went through conversion. Header and values are therefore plain text and formats may drift (RISK-09).

## 6. Acceptance criteria (template)

| ID | Criterion |
|----|-----------|
| AC-01 | With settings Portugal, EUR and profile `pt_montepio_v1`, the sample loads 1 statement and 24 transactions. |
| AC-02 | Searching the whole database file and all logs for the holder name and the account number (plaintext) finds nothing. |
| AC-03 | The statement stores `currency_code = EUR`; amounts are integers (for example a source value of `-8,99` is stored as `-899`). |
| AC-04 | A file whose currency cell says `USD`, processed under settings `EUR`, is rejected with `E-CURRENCY-MISMATCH` and quarantined. Setting `currency = "USD"` with the shipped EUR-only profile is rejected earlier with `E-CFG-PROFILE-MISMATCH`. |
| AC-05 | Setting the region to one whose pack or profile is missing is rejected with `E-CFG-REGION-UNSUPPORTED` (no silent fallback). |
| AC-06 | A description containing a valid Portuguese tax number, a valid IBAN or an e-mail address is stored with a token in place of that value and a `pii_finding` row. |
| AC-07 | A word added to the user PII rules file is detected without a code change. |
| AC-08 | Loading the same file twice results in one statement, the second run reported DUPLICATE. |
| AC-09 | A value such as `1.234,50` parses to `123450`; `1,234.50` is rejected under the Portuguese locale. |
| AC-10 | Changing any byte of an audit event makes `bse audit verify` report the first broken sequence number. |

## 7. Traceability (requirement to design)

| Requirement group | HLD section | LLD section |
|-------------------|-------------|-------------|
| FR-02, FR-09, FR-10, FR-11, FR-17 (region, currency) | HLD 3, 4 | LLD 3.1, 4.3, 4.4 |
| FR-07, SEC-01 to SEC-03 (hashing) | HLD 5 | LLD 4.1 |
| FR-08, SEC-11, SEC-13 (PII scan) | HLD 5 | LLD 3.3, 4.5 |
| FR-13, FR-15, FR-16 (load, audit) | HLD 6, 7 | LLD 5, 7 |
| SEC-04, SEC-05 (untrusted input) | HLD 5 | LLD 4.2 |

## 8. Open decisions
See `06_flaw_and_security_register.md` section 4 (D-01 to D-06).

## Addendum: categorisation and budget requirements
Detail: [categorisation_and_budget.md](categorisation_and_budget.md).

- **CAT-R1** A description containing a keyword rule's phrase takes that rule's merchant and category, overriding the vendor master.
- **CAT-R2** Categories form one tree of any depth; a parent's amount is the total of its branches.
- **BUD-R1** Shared items are persisted individually; shared budget = sum of monthly amount x multiplier, computed when needed.
- **REP-R1** The period heading and spend row follow the transactions selected for the report.
- **REP-R2** The monthly budget shows major categories; lower levels are collapsed until opened.
- **REP-R3** A report is not generated from a database without bank transactions.
- **REP-R4** The period in tab names and headings follows entered dates, else transaction dates.
- **REP-R5** Each imported transaction records a keyed hash of its bank name.
- **REP-R6** A report is reported as successful only after its totals reconcile with its transactions.
- **DB-R1** The database is backed up before its data or schema changes; if the backup fails, the change does not run.
- **DB-R2** Only the newest `database.backup_retain` backups are kept; the number is set per environment (default 10).
- **DB-R3** The database is backed up after every merged pull request, when the merge reaches the local `main`.
- **BUD-R2** Changes to income, budget items, categories and sharing are kept as versions with timestamped identifiers.
- **BUD-R3** A dated report uses the budget version in effect in each month of the range.
- **REP-R7** Loading a statement prompts for the bank name, which must match a configured bank.
- **SEC-B1** A statement is loaded only if its account is known for the bank it is filed under.
- **SEC-B2** Each configured bank has its own inbox folder, whose name gives the bank.
- **SEC-B3** The watcher processes a limited number of statements per hour.
- **CFG-B1** Region, currency, layout profile and overrides can be set for each bank.
- **ING-U1** Unmatched and budget update files are filed under processed, errors or quarantine, with a reason note.
- **ING-U2** A budget update file applies completely or not at all.
- **BNK-R1** A bank is onboarded from a sample statement; its region, currency and layout are stored in the database.
- **BNK-R2** Each bank has its own description to vendor and category mapping.
- **BNK-R3** Region differences are configuration (region packs and layout profiles), not code.
- **BNK-R4** Each bank account has its own profile, including its expected currency, and its own inbox folder.
