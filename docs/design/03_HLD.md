# High-Level Design (HLD)

| Item | Value |
|------|-------|
| Document | HLD for the Bank Statement Extract Agent (`bse`) |
| Version | 0.2.0-design, 2026-11-27 |
| Realises | SRS 0.2.0, SAD 0.2.0 |

## 1. Overview
The command-line process performs one extract run or stays in the foreground as an inbox watcher. The watcher waits for two unchanged scans, processes stable `.xlsx` files sequentially, and uses the same extraction pipeline: resolve settings, parse under the active **source context**, hash identifiers, scan descriptions, validate, load atomically and record an audit trail.

## 2. Module structure

| Module | Name | Responsibility | Key requirements |
|--------|------|----------------|------------------|
| M1 | `settings` | Load and validate layered settings; enforce allow-list for user layer | FR-14, FR-17, SEC-10 |
| M2 | `context` | Build the immutable `SourceContext` from region, currency, profile, region pack, currency table | FR-02, FR-09, FR-10, FR-11 |
| M3 | `reader` | Input guard (path, size, structure) and read-only workbook access | FR-01, FR-04, SEC-04, SEC-05 |
| M4 | `parsing` | Header block, table rows, money, dates (strict, locale-driven) | FR-03, FR-06, FR-09, FR-11 |
| M5 | `privacy` | Keyed hashing and PII scanner (built-in, region, header-seeded, user rules) | FR-07, FR-08, SEC-01 to SEC-03, SEC-11, SEC-13 |
| M6 | `validation` | Heading match, types, reconciliation, period check, currency match | FR-10, FR-12 |
| M7 | `persistence` | Repository interface, SQLite and PostgreSQL adapters, migrations | FR-13, FR-16, SEC-06 to SEC-08 |
| M8 | `audit` | Run record, chained audit events, allow-listed logging | FR-15, SEC-09 |
| M9 | `cli` | Orchestration, dry-run, summary, quarantine and archive handling | FR-01, FR-16, FR-18, FR-19 |
| M10 | `watcher` | Configurable foreground polling, stable-file detection, sequential processing and terminal file routing | FR-16, FR-21, FR-22, NFR-09 |

### 2.1 Component diagram
```mermaid
flowchart LR
    CLI["M9 CLI and orchestrator"]
    SET["M1 Settings loader"]
    CTX["M2 Source context"]
    RD["M3 Reader and input guard"]
    PRS["M4 Parsers"]
    PRV["M5 Hasher and PII scanner"]
    VAL["M6 Validator"]
    REP["M7 Repository"]
    AUD["M8 Audit and logging"]
    WATCH["M10 Inbox watcher"]
    FS[("Inbox, processed and errors")]
    CFG[("Config files")]
    DB[("Database")]
    SEC[("Secrets")]
    CLI --> SET
    CLI --> WATCH
    WATCH --> FS
    WATCH --> RD
    SET --> CFG
    SET --> CTX
    CTX --> CFG
    CLI --> RD
    RD --> PRS
    CTX --> PRS
    PRS --> PRV
    CTX --> PRV
    SEC --> PRV
    PRS --> VAL
    CTX --> VAL
    VAL --> REP
    PRV --> REP
    REP --> DB
    CLI --> AUD
    AUD --> REP
    SEC --> AUD
```

## 3. Source context: how region and currency flow through the system

The user chooses three things under `[source]` in the user settings: **region** (ISO 3166-1 alpha-2, template: `PT`), **currency** (ISO 4217, template: `EUR`) and **layout profile** (template: `pt_montepio_v1`). Module M2 turns them into one immutable `SourceContext` and fails closed if anything is missing.

| Step | Check | Failure code |
|------|-------|--------------|
| 1 | Region is a valid ISO 3166-1 code and a region pack exists | `E-CFG-REGION-UNSUPPORTED` |
| 2 | Currency is in the ISO 4217 table (gives the minor-unit exponent, e.g. EUR 2) | `E-CFG-CURRENCY-UNKNOWN` |
| 3 | Profile exists, lists the region in `supported_regions` and the currency in `supported_currencies` | `E-CFG-PROFILE-MISMATCH` |
| 4 | Currency is usual for the region (region pack list): otherwise a warning only | `W-CFG-UNUSUAL-CURRENCY` |
| 5 | Locale overrides (if allowed by the profile) are unambiguous: decimal separator differs from every thousands separator | `E-CFG-LOCALE-AMBIGUOUS` |

`SourceContext` contents: region, currency code and exponent, profile (header row, expected headings, column map, header-block map, row order), locale rules (separators, date formats, day-month order, time zone), region PII pack.

Where the context is used: the **parsers** (separators, dates, time zone, headings), the **validator** (compare file currency with configured currency), the **PII scanner** (region detectors such as Portuguese tax number, bank account and phone formats), and the **repository** (stores region code, currency code and profile version with every statement and run).

**Currency in the file is evidence, not configuration.** The file's own currency cell is compared with the configured currency; the file never changes the setting (FR-10).

## 4. Configuration layering

| Layer | File | Who edits | May set |
|-------|------|-----------|---------|
| 1 | `settings/base.toml` | Maintainers (version controlled) | All defaults, limits |
| 2 | `settings/<env>.toml` | Maintainers or deployment | database, logging, limits, `watcher.poll_seconds`, file paths and retention policy, `pii.allow_flag_only` |
| 3 | `user_settings.toml` | Settings owner (owner-only file, no secrets) | **Only**: `source.region`, `source.currency`, `source.profile`, `source.overrides.*`, `pii.action`, `pii.rules_file`, and lowering limits |
| 4 | Environment variables `BSE_*` | Deployment / secret store | environment name, keys, key id, database password |

Rules: later layers override earlier ones only for keys they are allowed to set; unknown keys are errors; the effective non-secret result is hashed (`settings_digest`) and stored with each run so a reviewer can see when settings changed.

## 5. Processing and security controls

### 5.1 Level-1 data flow diagram
```mermaid
flowchart LR
    BANK["Statement workbook"]
    USR["Operator and settings owner"]
    SEC["Secret store"]
    P1(("1 Resolve settings and source context"))
    P2(("2 Guard and open workbook"))
    P3(("3 Parse header block and table"))
    P4(("4 Hash identifiers"))
    P5(("5 Scan descriptions for PII"))
    P6(("6 Validate and reconcile"))
    P7(("7 Load atomically"))
    P8(("8 Record audit"))
    D1[("D1 Config files")]
    D2[("D2 Inbox, processed, errors and quarantine")]
    D3[("D3 Database")]
    USR --> D1
    D1 --> P1
    BANK --> D2
    D2 --> P2
    P1 -->|"source context"| P3
    P2 -->|"cell stream"| P3
    P3 -->|"identifier values"| P4
    SEC -->|"keys"| P4
    SEC -->|"audit key"| P8
    P3 -->|"description text"| P5
    P1 -->|"region pack and user rules"| P5
    P4 -->|"hashes and header seeds"| P5
    P4 -->|"hashes"| P6
    P5 -->|"scrubbed text and findings"| P6
    P3 -->|"typed rows"| P6
    P6 -->|"accepted statement"| P7
    P7 -->|"rows and findings"| D3
    P7 --> P8
    P2 --> P8
    P6 --> P8
    P8 -->|"audit events"| D3
    P6 -->|"rejected file"| D2
    P8 -->|"summary without PII"| USR
```

### 5.2 Control placement

| Control | Where | Requirement |
|---------|-------|-------------|
| File size, extension, sheet count, macros and external links rejected; read-only, no formula evaluation; hardened XML parsing | P2 | SEC-04 |
| Inbox-only path after resolving links | P2 | SEC-05 |
| HMAC hashing with domain separation; key id stored | P4 | SEC-01 to SEC-03 |
| Header-block name and account number seed the description scanner as literals | P4 to P5 | FR-08 |
| Scanner order: header seeds, checksum detectors, region pack, built-ins, user words, user patterns; longest match wins | P5 | FR-08 |
| Currency check, heading match, reconciliation | P6 | FR-10, FR-12 |
| Single transaction, parameterised SQL | P7 | FR-16, SEC-06 |
| Field allow-list for logs, audit details, summary | P8, all | SEC-09 |

### 5.3 Activity diagram (one run)
```mermaid
flowchart TD
    A(["Start run"]) --> B["Load layered settings"]
    B --> C{"Settings valid and allowed?"}
    C -- "no" --> X1["Audit and exit with E-CFG code"]
    C -- "yes" --> D["Build source context: region, currency, profile"]
    D --> E{"Region pack, currency and profile consistent?"}
    E -- "no" --> X1
    E -- "yes" --> F["Load keys from secrets"]
    F --> G{"Key present and long enough?"}
    G -- "no" --> X1
    G -- "yes" --> H["Guard file: path, size, type, structure"]
    H --> I{"Accepted?"}
    I -- "no" --> Q["Quarantine file, audit E-FILE code"]
    I -- "yes" --> J["Read header block and table"]
    J --> K{"Headings match profile?"}
    K -- "no" --> Q
    K -- "yes" --> L{"File currency equals configured currency?"}
    L -- "no" --> Q
    L -- "yes" --> M["Parse money and dates with locale rules"]
    M --> N{"All values parse strictly?"}
    N -- "no" --> Q
    N -- "yes" --> O["Hash holder name and account number"]
    O --> P["Scan descriptions for PII and redact all detected spans"]
    P --> R["Reconcile balances and check period"]
    R --> S{"Dry run?"}
    S -- "yes" --> T["Audit and print summary"]
    S -- "no" --> U{"Statement already loaded?"}
    U -- "yes" --> V["Audit DUPLICATE and print summary"]
    U -- "no" --> W["Insert in one transaction"]
    W --> Y{"Commit succeeded?"}
    Y -- "no" --> Z["Rollback, audit E-DB code"]
    Y -- "yes" --> AA["Audit COMPLETED, apply after-success rule"]
    AA --> T
    X1 --> END(["End"])
    Q --> END
    T --> END
    V --> END
    Z --> END
```

## 6. Database design

### 6.1 Entity-relationship diagram
```mermaid
erDiagram
    EXTRACT_RUN ||--o{ STATEMENT : produces
    STATEMENT ||--o{ STATEMENT_TRANSACTION : contains
    STATEMENT ||--o{ PII_FINDING : has
    STATEMENT_TRANSACTION |o--o{ PII_FINDING : may_have
    EXTRACT_RUN |o--o{ AUDIT_EVENT : records
    EXTRACT_RUN }o..o{ SOURCE_HEADING_MAP : uses_profile
    EXTRACT_RUN {
        text run_id PK
        text environment
        text profile_id
        text region_code
        text currency_code
        text status
        text hmac_key_id
        text settings_digest
    }
    STATEMENT {
        text statement_id PK
        text run_id FK
        text account_hash
        text holder_hash
        text currency_code
        date period_from
        date period_to
        int ledger_balance_minor
    }
    STATEMENT_TRANSACTION {
        int transaction_id PK
        text statement_id FK
        int row_no
        date movement_date
        date value_date
        text description
        int amount_minor
        int ledger_balance_minor
        text row_fingerprint
    }
    PII_FINDING {
        int finding_id PK
        text statement_id FK
        int transaction_id FK
        text rule_id
        text rule_source
        text category
        text token
    }
    AUDIT_EVENT {
        int seq PK
        text run_id FK
        text event_type
        text prev_hash
        text event_hash
    }
    SOURCE_HEADING_MAP {
        text profile_id PK
        text canonical_field PK
        text source_heading
        int ordinal
    }
```
Full column list, types, keys and indexes: `04_LLD.md` section 5 (database schema).

### 6.2 Design notes
- `currency_code` and `region_code` are stored on the run and the statement, so later stages never infer currency.
- Amounts are integer minor units; the exponent comes from the currency table and is not stored per row (derivable from `currency_code`).
- The heading map keeps the **source headings** (C-02) per profile; physical columns are ASCII names (ADR-10, D-01).
- `description` holds the scrubbed text; `pii_finding` holds rule id, category and token, never the original value.
- Statement identity lookup: account hash, period and currency. Exact duplicate detection compares the full multiset of row fingerprints; changed rows create a new revision (FR-13). Migration `0003` removes the former unique constraint and adds a lookup index.
- `v_import_run` maps `COMPLETED` to `SUCCESS`, `DUPLICATE` to `NO_ACTION`, and rejected/failed runs to `FAILURE`; `rows_loaded` is exposed as `rows_added`.

## 7. Run lifecycle (state machine)

```mermaid
stateDiagram-v2
    [*] --> Initialised
    Initialised --> ConfigValidated: settings and context valid
    Initialised --> Rejected: E-CFG
    ConfigValidated --> FileAccepted: input guard passed
    ConfigValidated --> Rejected: E-FILE
    FileAccepted --> Parsed: headings, currency and values valid
    FileAccepted --> Rejected: E-LAYOUT or E-PARSE or E-CURRENCY
    Parsed --> Scanned: identifiers hashed and PII scanned
    Scanned --> Validated: checks done
    Validated --> Skipped: dry run
    Validated --> Duplicate: matching row-fingerprint set exists
    Validated --> Loading: begin transaction
    Loading --> Completed: commit
    Loading --> Failed: error and rollback
    Rejected --> [*]
    Skipped --> [*]
    Duplicate --> [*]
    Completed --> [*]
    Failed --> [*]
```

| State | Persisted `status` | Audit event | File disposition |
|-------|--------------------|-------------|------------------|
| Rejected | REJECTED | `RUN_REJECTED` with code | CLI quarantine; watcher errors folder |
| Duplicate | DUPLICATE | `RUN_DUPLICATE` | CLI after-success rule; watcher processed folder |
| Completed | COMPLETED | `RUN_COMPLETED` | CLI after-success rule; watcher processed folder |
| Failed | FAILED | `RUN_FAILED` with code | CLI left in inbox; watcher errors folder |
| Skipped (dry run) | none (no write) | `RUN_DRY` | left in inbox |

In watcher mode, the persisted outcomes are presented as `SUCCESS`, `NO_ACTION` or `FAILURE`; successful and exact-duplicate inputs move to `files.archive` (processed), while rejected and failed inputs move to `files.errors`. The one-file CLI continues to apply `files.after_success` and `files.quarantine`.

## 8. Error handling strategy
Fail closed. Rejection before load never leaves partial data. Warnings (`W-`) are counted and stored in the run record. Messages contain codes and counts only. Details in `04_LLD.md` section 8.

## 9. Requirement coverage (summary)
All FR, NFR and SEC IDs in the SRS map to a module in section 2; the mapping for region, currency, hashing and PII scanning is in SRS section 7.
