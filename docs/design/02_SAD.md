# System Architecture Document (SAD)

| Item | Value |
|------|-------|
| Document | SAD for the Bank Statement Extract Agent (`bse`) |
| Version | 0.2.0-design, 2026-11-27 |
| Audience | Architects, security reviewers, other agents |
| Status | Design baseline; nothing in this document has been deployed |

## 1. Goals and quality attributes (ranked)

| Rank | Attribute | Meaning here |
|------|-----------|--------------|
| 1 | Security | PII never stored in plaintext; untrusted input; least privilege; tamper-evident audit (SEC-01 to SEC-15) |
| 2 | Correctness | Strict parsing, exact money arithmetic, validation before load, atomic load |
| 3 | Configurability | Same code for four environments; region, currency and layout chosen by the user (C-01, C-06) |
| 4 | Frugality | No AI tokens at run time, few dependencies (C-04, NFR-02, NFR-03) |
| 5 | Reviewability | Stable IDs, text diagrams, flaw register, version register |

## 2. System context (C4 level 1)

```mermaid
flowchart TB
    OP(["Operator or orchestrator"])
    OWN(["Settings owner"])
    BANK["Bank statement workbook (xlsx), untrusted"]
    SYS["bse: Bank Statement Extract Agent"]
    DB[("Environment database")]
    KMS["Secret store or environment secrets"]
    LOG["Log sink"]
    OP -->|"runs CLI"| SYS
    OWN -->|"edits user settings and PII rules"| SYS
    BANK -->|"file dropped into inbox"| SYS
    KMS -->|"hash keys and audit key"| SYS
    SYS -->|"parameterised SQL"| DB
    SYS -->|"allow-listed structured logs"| LOG
```

External integrations at run time are limited to: the inbox folder, the database, the secret source and the log sink. **There is no network call to any AI service or any third-party API.**

## 3. Containers and components (C4 level 2)

| Container | Technology (see `05_software_versions.md`) | Responsibility |
|-----------|--------------------------------------------|----------------|
| `bse` CLI process | Python | Runs one extraction or a foreground inbox watcher; no listening port |
| Settings and profile files | TOML files | Base, per-environment, user settings, region packs, layout profiles, PII rules, currency table |
| Database | SQLite (development), PostgreSQL (other environments) | Statements, transactions, PII findings, run records, audit events |
| Inbox, quarantine, processed, errors folders | File system | Untrusted input, rejected files, terminal file routing and retention |

There is no server, queue or web tier. If an agent runtime invokes the tool, it does so by running the CLI; the agent runtime is not part of this system.

## 4. Security architecture

### 4.1 Trust boundaries

```mermaid
flowchart LR
    subgraph UNTRUSTED["Untrusted zone"]
        WB["Statement workbook"]
    end
    subgraph SEMI["User-controlled zone"]
        US["User settings and PII rules"]
    end
    subgraph TRUSTED["Application trust zone: bse process"]
        V["Input guard and parser"]
        H["Hasher and PII scanner"]
        R["Repository"]
    end
    subgraph SECRET["Secret zone"]
        K["Keys"]
    end
    subgraph DATA["Data zone"]
        DBZ[("Database")]
    end
    WB -->|"B1: size, type, path checks"| V
    US -->|"B2: schema and allow-list"| V
    K -->|"B3: env var only"| H
    V --> H
    H --> R
    R -->|"B4: TLS and least-privilege role"| DBZ
```

| Boundary | Threat addressed | Control |
|----------|------------------|---------|
| B1 | Malicious or malformed workbook (zip bomb, XML expansion, external links, macros, huge rows, path tricks) | Limits, extension and structure checks, hardened XML parser, read-only mode, resolved-path check (SEC-04, SEC-05) |
| B2 | A settings change that weakens security or causes mis-parsing | Allow-list of user-overridable keys; strict schema; unknown keys rejected; region and currency validated against registry (SEC-10) |
| B3 | Key disclosure | Keys only from environment or secret store; never in files, logs or DB (SEC-01, SEC-02) |
| B4 | SQL injection, over-privileged account, eavesdropping | Parameterised SQL, role split, TLS verify (SEC-06 to SEC-08) |

### 4.2 Data classification

| Class | Examples | Storage rule |
|-------|----------|--------------|
| Direct identifier | holder name, account number | Never stored in plaintext; HMAC hash only |
| Quasi-identifier | description text, branch | Scanned; detected spans replaced by tokens (default) |
| Financial | amounts, balances | Stored (integers); not PII by themselves but sensitive |
| Secret | hash key, audit key | Outside the system; never logged |
| Sensitive configuration | user PII word list (may contain real names) | Owner-only file, not in version control (SEC-11) |

> Pseudonymisation note: a keyed hash is **pseudonymisation, not anonymisation**. Under the EU GDPR (applicable to Portugal) pseudonymised data can still be personal data, and descriptions can still reveal behaviour. Legal review is recommended before real data is used (RISK-05).

## 5. Architecture decisions

| ADR | Decision | Reasons | Alternatives rejected | Risks recorded |
|-----|----------|---------|-----------------------|----------------|
| ADR-01 | Deterministic code in the data path; no AI model at run time. A disabled extension point may later receive only heading text for diagnosing layout drift. | C-04 token economy; removes prompt-injection from statement text; reproducible | LLM-based field extraction | RISK-12 |
| ADR-02 | PII hashed with HMAC-SHA-256 using a secret key, domain-separated by field, key id stored | Account numbers and names are low-entropy, so an unkeyed or merely salted hash can be brute-forced by anyone with the database; a secret key blocks that | Plain SHA-256, per-row salt (not joinable), Argon2 (slow, not needed when a key exists) | RISK-02, RISK-03 |
| ADR-03 | SQLite for development behind a repository interface; PostgreSQL for other environments; plain SQL migrations, no ORM | Smallest dependency surface; same logical schema; reviewable SQL | ORM, DuckDB, cloud-only | RISK-07 |
| ADR-04 | Four configuration layers: base file < environment file < user settings < environment variables (secrets only). Each layer may set only its allowed keys. | Moves code between environments without edits; limits what a user file can change | One flat file; code constants | RISK-06 |
| ADR-05 | **Source profile and region pack**: region (ISO 3166-1), currency (ISO 4217) and layout profile are user settings; the profile holds headings, locale rules and header-block map; the region pack holds regional PII detectors | Template is Portugal and EUR today; other banks and countries differ in language, separators, dates, identifiers | Hard-coded Portuguese parsing | RISK-04, RISK-09 |
| ADR-06 | Money stored as integer minor units with the currency's exponent; strict locale parsing; no floats | Avoids rounding errors and the `1,234` / `1.234` ambiguity | DECIMAL in SQLite (no exact type), floats | RISK-04 |
| ADR-07 | Atomic load; an indexed account/period/currency identity groups revisions, while row-fingerprint multisets determine exact duplicates | Safe re-runs without discarding changed statement data | One unique statement per identity | none |
| ADR-08 | Runtime audit events chained with HMAC under a separate audit key; append-only privileges | Tamper evidence even if the DB is writable | Plain log table | RISK-08 |
| ADR-09 | Detected PII in transaction descriptions is always **redacted with a token**, regardless of global or per-rule `flag_only`; configured flag-only behavior remains available for other scanned fields where the environment permits it | Preserve useful transaction text while ensuring detected description PII does not persist in readable form | Store flagged spans unchanged (rejected for transaction descriptions); hash whole description (rejected by A-1) | D-02 |
| ADR-10 | Physical column names are ASCII snake_case; source headings stored in a heading map and exposed by a view for the shipped profile | Portable SQL, no dynamic DDL from configuration | Quoted original headings as column names | D-01 |

## 6. Deployment view

```mermaid
flowchart TB
    subgraph DEV["Dev: developer machine or sandbox"]
        D1["bse process"]
        D2[("SQLite file, owner-only")]
        D3["Synthetic files in inbox"]
        D1 --> D2
        D3 --> D1
    end
    subgraph TEST["Testing: CI runner container"]
        T1["bse process"]
        T2[("PostgreSQL service container")]
        T1 --> T2
    end
    subgraph STG["Staging: scheduled container job (target)"]
        S1["bse process"]
        S2[("Managed PostgreSQL, TLS")]
        S3["Secret store"]
        S3 --> S1
        S1 --> S2
    end
    subgraph PRD["Production: same image as Staging (target)"]
        P1["bse process"]
        P2[("Managed PostgreSQL, TLS")]
        P3["Secret store"]
        P3 --> P1
        P1 --> P2
    end
```

Only Dev exists in this mock project; Testing, Staging and Production are **targets** described so the code and settings are ready for them.

### 6.1 Environment matrix

| Aspect | Dev | Testing | Staging | Production |
|--------|-----|---------|---------|------------|
| Database driver | sqlite | postgres | postgres | postgres |
| Database location | owner-only file outside repo | ephemeral container | managed, private network | managed, private network |
| TLS to database | n/a | optional | verify-full | verify-full |
| Hash key source | local key file (mode 600) via env | CI secret | secret store | secret store |
| Key distinct from other envs | yes | yes | yes | yes |
| Data class | synthetic | synthetic | real or masked | real |
| `pii.allow_flag_only` | true | true | false | false |
| Original file after success | keep | delete | delete | delete |
| Log level | DEBUG allowed (allow-list still applies) | INFO | INFO | INFO |
| DB role | owner | app and migrator | app and migrator | app and migrator |
| Limits (max file size, rows) | defaults | defaults | defaults | defaults, user may only lower |

## 7. Cross-cutting concerns

| Concern | Approach |
|---------|----------|
| Configuration | Layered TOML, validated; effective non-secret settings hashed into `settings_digest` and stored per run |
| Region and currency | Resolved once at start into an immutable `SourceContext` (region, currency and exponent, profile, locale, region pack) passed to all components |
| Error handling | Typed errors with codes (`E-` rejects, `W-` warnings); fail closed; no partial load |
| Logging | Structured, allow-listed fields only; no cell values |
| Audit | Application audit events in the database (chained); development history in `../audit_trail/` |
| Versioning | Application, profile, region pack, currency table, schema migration versions all recorded |
| Supply chain | Pinned dependencies with hashes; vulnerability scan; software version register |
| Backup and retention | Database backup policy belongs to the environment; original files per SEC-14 |

## 8. Constraints and known limits
- Reads `.xlsx` only (RISK-09).
- One account and currency per statement (A-02).
- Duplicate detection across overlapping statements is a Transform concern (D-05).
- Hash key rotation changes hashes for new data; old and new cannot be joined without a re-extract (RISK-02).

## 9. Review checklist for this document
- [ ] Is any secret reachable from a file, log, argument list or error message?
- [ ] Can a user setting weaken hashing, limits or database access?
- [ ] Does any decision depend on the environment name instead of a setting?
- [ ] Is every external interaction listed in section 2?
- [ ] Do all ADR risks appear in `06_flaw_and_security_register.md`?

Hashing algorithms, libraries, exceptions and their enforcement: [security policy](../security_policy.md).
