# Low-Level Design (LLD)

| Item | Value |
|------|-------|
| Document | LLD for the Bank Statement Extract Agent (`bse`) |
| Version | 0.2.0-design, 2026-11-27 |
| Realises | HLD 0.2.0 |
| Implementation | Code exists since 2026-11-27 under `application/`; see section 11 for status and deviations from this design. |
| Note | Algorithms in section 4 that use checksums were verified on 2026-11-27 with public example numbers (NIF `999999990` valid, `999999991` invalid; NIB `000201231234567890154` valid; IBAN `PT50000201231234567890154` valid; Luhn `4111111111111111` valid). Code is described in section 11. |

## 1. Package layout

```
bse/
  pyproject.toml
  requirements.lock            # hash-pinned (see 05_software_versions.md)
  src/bse/
    cli.py                     # M9  commands, exit codes
    pipeline.py                # M9  orchestration of one run
    watcher.py                 # M10 stable polling and file routing
    errors.py, logs.py         # typed errors, allow-listed logging
    settings.py                # M1  layered loader, allow-list
    context.py                 # M2  SourceContext, CurrencyRegistry
    reader.py                  # M3  InputGuard, WorkbookReader
    parsing/{money.py, dates.py, header_block.py, table.py}   # M4
    privacy/{hasher.py, rules.py, scanner.py, checksums.py}   # M5
    validation.py              # M6
    persistence/{base.py, sqlite.py, postgres.py, migrations/{sqlite,postgres}/}   # M7
    audit.py                   # M8
  settings/{base.toml, dev.toml, test.toml, staging.toml, prod.toml}
  profiles/pt_montepio_v1.toml
  regions/PT.toml
  reference/currencies.toml
  user/{user_settings.toml.example, pii_rules.user.toml.example}
  tests/
```
Real `user_settings.toml` and `pii_rules.user.toml` live outside the repository (owner-only) and are never committed (SEC-11).

## 2. Class diagram

```mermaid
classDiagram
    class ExtractOrchestrator {
        +run(input_path, dry_run) RunResult
    }
    class SettingsLoader {
        +load(env_name, user_path) Settings
    }
    class Settings {
        +environment str
        +source SourceSettings
        +pii PiiSettings
        +limits Limits
        +settings_digest() str
    }
    class SourceSettings {
        +region str
        +currency str
        +profile_id str
        +overrides dict
    }
    class SourceContext {
        +region_code str
        +currency CurrencyInfo
        +profile SourceProfile
        +locale LocaleRules
        +region_pack RegionPack
    }
    class CurrencyInfo {
        +code str
        +exponent int
    }
    class SourceProfile {
        +profile_id str
        +version str
        +header_row int
        +expected_headings list
        +column_map dict
        +header_block_map dict
        +row_order str
    }
    class LocaleRules {
        +decimal_separator str
        +thousands_separators list
        +date_formats list
        +day_first bool
        +timezone str
    }
    class RegionPack {
        +region_code str
        +usual_currencies list
        +rules list
    }
    class InputGuard {
        +check(path, limits) None
    }
    class WorkbookReader {
        +open(path) None
        +rows() Iterator
        +close() None
    }
    class MoneyParser {
        +parse(text, currency, locale) int
    }
    class DateParser {
        +parse(value, locale) date
    }
    class PiiHasher {
        +key_id str
        +hash_field(domain, value) str
        +token(category, value) str
        +fingerprint(parts) str
    }
    class PiiRule {
        <<abstract>>
        +rule_id str
        +category str
        +source str
        +action str
        +find(text) list
    }
    class ChecksumRule
    class RegexRule
    class WordListRule
    class PiiScanner {
        +scan(text) ScanResult
        +add_seed(value, category) None
    }
    class Validator {
        +check_headings(found, profile) None
        +check_currency(file_code, configured) None
        +reconcile(rows, order) list
    }
    class Repository {
        <<interface>>
        +begin() None
        +statement_exists(key) bool
        +insert_statement(statement) None
        +insert_transactions(rows) None
        +insert_findings(findings) None
        +commit() None
        +rollback() None
    }
    class SqliteRepository
    class PostgresRepository
    class AuditLogger {
        +event(event_type, run_id, detail) None
        +verify_chain() int
    }
    ExtractOrchestrator --> SettingsLoader
    ExtractOrchestrator --> SourceContext
    ExtractOrchestrator --> InputGuard
    ExtractOrchestrator --> WorkbookReader
    ExtractOrchestrator --> Validator
    ExtractOrchestrator --> PiiScanner
    ExtractOrchestrator --> PiiHasher
    ExtractOrchestrator --> Repository
    ExtractOrchestrator --> AuditLogger
    SettingsLoader --> Settings
    Settings --> SourceSettings
    SourceContext --> CurrencyInfo
    SourceContext --> SourceProfile
    SourceContext --> LocaleRules
    SourceContext --> RegionPack
    MoneyParser --> LocaleRules
    DateParser --> LocaleRules
    PiiScanner --> PiiRule
    PiiRule <|-- ChecksumRule
    PiiRule <|-- RegexRule
    PiiRule <|-- WordListRule
    Repository <|.. SqliteRepository
    Repository <|.. PostgresRepository
    AuditLogger --> Repository
```

## 3. Configuration schemas

All files carry `schema_version = 1`. Unknown keys are errors (`E-CFG-UNKNOWN-KEY`). Files must not be group- or world-writable (`E-CFG-FILE-PERMS`).

### 3.1 User settings (`user_settings.toml`): region and currency
```toml
schema_version = 1

[source]
region   = "PT"              # ISO 3166-1 alpha-2, must have a region pack
currency = "EUR"             # ISO 4217, must be in reference/currencies.toml
profile  = "pt_montepio_v1"  # layout profile; must list this region and currency

[source.overrides]           # optional; only keys the profile marks as overridable
# decimal_separator = ","
# thousands_separators = [".", " "]

[pii]
action     = "redact"                     # "redact" or "flag"; "flag" only if environment allows
rules_file = "~/.config/bse/pii_rules.user.toml"
```
User-overridable keys (allow-list, SEC-10): `source.region`, `source.currency`, `source.profile`, `source.overrides.*`, `pii.action`, `pii.rules_file`, and any `limits.*` key **lowered** below the environment value. Everything else is rejected with `E-CFG-NOT-ALLOWED`.

### 3.2 Layout profile (`profiles/pt_montepio_v1.toml`)
```toml
schema_version = 1

[profile]
id = "pt_montepio_v1"
version = "1.0.0"
supported_regions    = ["PT"]
supported_currencies = ["EUR"]
header_row = 9               # 1-based sheet row of the table header
row_order  = "asc"           # "asc" or "desc" by movement date
allow_locale_override = false

[locale]
language = "pt-PT"
decimal_separator    = ","
thousands_separators = [".", " ", "\u00a0", "\u202f"]
negative_styles      = ["leading_minus"]
date_formats         = ["%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"]
day_first            = true
timezone             = "Europe/Lisbon"

[columns]                    # canonical field = heading exactly as in the bank file
movement_date  = "DATA MOV."
value_date     = "DATA VALOR"
description    = "DESCRIÇÃO"
amount         = "IMPORTÂNCIA"
ledger_balance = "SALDO CONTABILÍSTICO"

[header_block]
pairs    = [[1, 2], [3, 4], [5, 6], [7, 8]]     # [label row, value row]
required = ["currency_code", "account_number", "holder_name", "period_text", "ledger_balance"]
period_regex = 'De\s+(\d{4}-\d{2}-\d{2})\s+a\s+(\d{4}-\d{2}-\d{2})'

[header_block.labels]        # source label -> canonical field
"Balcão"                   = "branch_name"
"Produto da conta"         = "product_name"
"Moeda"                    = "currency_code"
"Nª Conta"                 = "account_number"      # identifier: hash only
"Nome 1º Titular"          = "holder_name"         # identifier: hash only
"Movimentos"               = "period_text"
"Data/hora Consulta"       = "queried_at"
"Saldo Contabilístico"     = "ledger_balance"
"Saldo Descob. Autorizado" = "overdraft_limit"
"Saldo Indisponível"       = "unavailable_balance"
"Saldo Cativo"             = "reserved_balance"
"Saldo Autorizado"         = "authorised_balance"
"Saldo Disponível"         = "available_balance"
```
Profile load rules: `day_first = true` rejects any `date_formats` entry with month before day; `%y` (two-digit year) is rejected; decimal separator must not appear in `thousands_separators`.

### 3.3 PII rules

Region pack (`regions/PT.toml`, shipped, version controlled):
```toml
schema_version = 1
[region]
code = "PT"
usual_currencies = ["EUR"]

[[rule]]
id = "PT-NIF"
type = "checksum"            # 9 digits, mod-11 check digit
category = "TAX_ID"
personal_prefixes = ["1", "2", "3"]   # company numbers (5, 6, 8, 9) are not personal data of a natural person
action = "redact"

[[rule]]
id = "PT-NIB"
type = "checksum"            # 21 digits, check = 98 - ((first 19 digits * 100) mod 97)
category = "BANK_ACCOUNT"
action = "redact"

[[rule]]
id = "PT-PHONE"
type = "regex"
pattern = '(?<!\d)(?:\+351[ ]?|00351[ ]?)?[29]\d{2}[ ]?\d{3}[ ]?\d{3}(?!\d)'
category = "PHONE"
action = "redact"

[[rule]]
id = "PT-POSTCODE"
type = "regex"
pattern = '(?<!\d)\d{4}-\d{3}(?!\d)'
category = "ADDRESS_PART"
action = "redact"

[[rule]]
id = "PT-TRANSFER-COUNTERPARTY"
type = "regex"
pattern = '^(?:TRF\.?|TRANSF\.?)\s+(?:P/\s*|DE\s+)?(?P<pii>.+)$'
group = "pii"                # only this group is replaced
category = "PERSON_NAME"
action = "redact"
enabled = false              # shipped disabled: counterparty names are often needed for budgeting (D-03)
```

Built-in rules (all regions, in code): `BI-EMAIL` (regex), `BI-IBAN` (candidate regex plus mod-97), `BI-PAN` (13 to 19 digits with optional separators plus Luhn), `BI-PHONE-INTL` (international format), `BI-LONGDIGITS` (9 or more standalone consecutive digits not matched by another rule; **flag only**). Long digit strings embedded in words, dotted domains, slash-delimited URL paths or hyphenated references are not treated as this weak account-like candidate.

Before transaction descriptions are persisted, the pipeline forces redaction for every matched span, including findings whose rule or global action is flag-only. Standalone long numeric references can still be false positives; tune configured rules to reduce them. Only PII recognized by the configured detectors and rules can be masked.

User rules (`pii_rules.user.toml`, owner-only, **sensitive**):
```toml
schema_version = 1

[[word_list]]
id = "USR-FAMILY"            # must match ^USR-[A-Z0-9_-]{1,40}$
category = "PERSON_NAME"
words = ["EXAMPLE PERSON", "EXAMPLE STREET"]   # invented here; real names stay out of version control
whole_word = true
action = "redact"

[[regex]]
id = "USR-EMPLOYER-REF"
category = "CUSTOM"
pattern = 'REF\s?\d{6,}'
flags = ["IGNORECASE"]
action = "flag"
```
Limits: at most 5,000 words, each 2 to 80 characters; at most 100 regular expressions, each at most 200 characters; allowed flags `IGNORECASE`, `MULTILINE`; no back-references. Categories: `PERSON_NAME`, `TAX_ID`, `BANK_ACCOUNT`, `PHONE`, `EMAIL`, `CARD`, `ADDRESS_PART`, `ACCOUNT_LIKE`, `CUSTOM`.

### 3.4 Environment settings (`settings/dev.toml` and `settings/prod.toml`)
```toml
# dev.toml
schema_version = 1
[environment]
name = "dev"
[database]
driver = "sqlite"
path   = "~/.local/share/bse/dev.sqlite3"   # outside the repository, created with mode 600
[files]
inbox = "~/bse/inbox"
quarantine = "~/bse/quarantine"
archive = "~/bse/processed"    # watcher success and no-action destination
errors = "~/bse/errors"        # watcher failure destination
after_success = "keep"
[watcher]
poll_seconds = 5               # environment override; 1..3600
[pii]
allow_flag_only = true
[logging]
level = "DEBUG"
```
```toml
# prod.toml
schema_version = 1
[environment]
name = "prod"
[database]
driver = "postgres"
host = "db.internal.example"      # placeholder
port = 5432
dbname = "bse"
user = "bse_app"                   # insert and select only; password from BSE_DB_PASSWORD
sslmode = "verify-full"
sslrootcert = "/etc/bse/ca.pem"
[files]
inbox = "/var/bse/inbox"
quarantine = "/var/bse/quarantine"
archive = "/var/bse/processed"
errors = "/var/bse/errors"
after_success = "delete"
[watcher]
poll_seconds = 5
[pii]
allow_flag_only = false
[logging]
level = "INFO"
```

### 3.5 Watcher and run history
`watcher.poll_seconds` is an integer from 1 to 3600, set in `base.toml` and overridable in each environment file; development explicitly uses 5 seconds. The foreground watcher accepts only direct, non-symlink `.xlsx` files and waits for two consecutive scans with the same size and modification time. Producers should write to a temporary name and atomically rename into the inbox when possible. Files are processed sequentially. `COMPLETED` and exact `DUPLICATE` runs route to the processed folder; `REJECTED` and `FAILED` runs route to the errors folder with a code-only reason sidecar.

The duplicate lookup scopes by keyed account hash, period and currency, then compares the complete multiset of row fingerprints. An exact match becomes `DUPLICATE` / `NO_ACTION`; changed rows become a new statement revision. `v_import_run` exposes the scrubbed import file name, mapped outcome and rows added (`rows_loaded`).

### 3.6 Base limits (`settings/base.toml`)
```toml
schema_version = 1
[limits]
max_file_bytes = 10485760          # 10 MiB
max_uncompressed_bytes = 104857600 # 100 MiB
max_zip_entries = 200
max_compression_ratio = 100
max_rows = 50000
max_columns = 20
max_cell_chars = 1000
max_description_chars = 256
[validation]
reconcile = "warn"                 # "warn", "reject" or "off"
period    = "warn"
[pii]
action = "redact"
seed_min_part_len = 4
[hashing]
token_hex_len = 12
```

### 3.7 Currency table (`reference/currencies.toml`)
```toml
schema_version = 1
table_date = "2026-11-27"           # review against ISO 4217 amendments (RISK-11)
[[currency]]
code = "EUR"
exponent = 2
[[currency]]
code = "USD"
exponent = 2
[[currency]]
code = "JPY"
exponent = 0
```
Only a subset is shipped at first; unknown codes are rejected, never guessed.

### 3.8 Environment variables (secrets and selection)
| Variable | Meaning | Rule |
|----------|---------|------|
| `BSE_ENV` | `dev`, `test`, `staging`, `prod` | selects layer 2 file |
| `BSE_HMAC_KEY` | base64url key, at least 32 bytes | `E-KEY-MISSING`, `E-KEY-WEAK` |
| `BSE_HMAC_KEY_ID` | label such as `k2026a`, `^[a-z0-9_-]{3,32}$` | stored with every hash |
| `BSE_AUDIT_KEY` | separate key for the audit chain | same rules |
| `BSE_DB_PASSWORD` | database password (non-dev) | never logged |

## 4. Algorithms

### 4.1 Hashing (M5)
```
normalise(domain, v):
    v = unicode_normalize_NFKC(v).strip()
    if domain == "account_number": v = remove_all_whitespace_and_hyphens(v).upper()
    else: v = collapse_whitespace(v).casefold()
digest(domain, v) = HMAC_SHA256(key, utf8(domain) || 0x1F || utf8(normalise(domain, v)))   # hex, 64 chars
token(category, v) = "[PII:" + category + ":" + first_N_hex(digest("pii_token:" + category, v)) + "]"   # N = hashing.token_hex_len
fingerprint(parts) = digest("row_fingerprint", join(parts, 0x1F))
```
Domains: `holder_name`, `account_number`, `row_fingerprint`, `pii_token:<CATEGORY>`. Equal values in different domains give different digests. Verification uses `hmac.compare_digest`. Cell text containing control characters below 0x20 (other than tab) is rejected so the separator cannot be forged.

### 4.2 Input guard (M3)
Checks in this order, stopping at the first failure:
1. Path: resolve (`strict`), must be a regular file, not a symbolic link, and inside the resolved inbox (`E-FILE-PATH`).
2. Extension `.xlsx` and first bytes `PK\x03\x04` (`E-FILE-FORMAT`).
3. Size at most `max_file_bytes` (`E-FILE-TOO-LARGE`).
4. Zip central directory: entries at most `max_zip_entries`, total uncompressed at most `max_uncompressed_bytes`, ratio at most `max_compression_ratio`, no entry name with `..` or absolute path (`E-FILE-STRUCTURE`).
5. Reject if `xl/vbaProject.bin` exists (`E-FILE-MACRO`) or `xl/externalLinks/` exists (`E-FILE-LINKS`).
6. Assert `openpyxl.xml.DEFUSEDXML` is true at start-up; otherwise refuse to run (fail closed).
7. Open with `read_only=True`, `data_only=True`, `keep_links=False`; use the first sheet only; stop after `max_rows`; close the workbook in all cases.

Formulas are never evaluated; a cell with no cached value is treated as empty. Cell text is data and is never executed, never used as a path, a format string or an SQL fragment.

### 4.3 Money parsing (M4), strict and locale-driven
Input: text (or a numeric cell), `currency.exponent`, locale rules.
1. Normalise: strip, remove nothing else yet.
2. Sign: apply the allowed `negative_styles` (`leading_minus`, optionally `trailing_minus`, `parentheses`).
3. Match one of two patterns built from the locale: plain `\d+` or grouped `\d{1,3}(S\d{3})+` (S is one thousands separator, the same one throughout), optionally followed by the decimal separator and digits.
4. Fraction digits greater than the exponent: `E-PARSE-PRECISION` (so `12,345` under the Portuguese locale is rejected, never read as 12345). Fewer digits are padded.
5. Result: sign times (integer part times 10^exponent plus fraction), as an integer.
6. Numeric cells: `Decimal` or `int` accepted; `float` converted with `Decimal(repr(x))`, then the same precision check, plus warning `W-PARSE-NUMERIC-CELL`.

| Input (Portugal, EUR) | Result |
|-----------------------|--------|
| `-8,99` | -899 |
| `660,04` | 66004 |
| `1.234,50` | 123450 |
| `1 234,50` (space or no-break space) | 123450 |
| `0,00` | 0 |
| `1,234.50` | rejected `E-PARSE-MONEY` |
| `12,345` | rejected `E-PARSE-PRECISION` |
| empty | rejected unless the field is optional |

Under a profile with decimal `.` and thousands `,` and currency `USD`, `1,234.50` gives 123450; with `JPY` (exponent 0) a decimal part is rejected.

### 4.4 Date and time parsing (M4)
- Date cell: `datetime` with a non-midnight time in a date column is rejected (`E-PARSE-DATE-TIME`); otherwise `.date()`.
- Text: try the profile's `date_formats` in order with `strptime`; if two formats both succeed with different dates the value is ambiguous and rejected (`E-PARSE-DATE`).
- `queried_at`: stored as local time text plus the profile time zone name; no conversion is done at Extract (avoids guessing daylight-saving ambiguity).
- Period: `period_regex` yields two dates; `period_from` must not be after `period_to`.

### 4.5 PII scanner (M5)
```
scan(text):
    if len(text) > max_description_chars: reject E-PARSE-TOO-LONG
    folded = fold(text)            # per character: base letter of NFD, lower case (length preserving)
    spans = []
    spans += seeds(folded)                     # priority 100  header name, name parts of length >= seed_min_part_len, account number
    spans += checksum_rules(text)              # priority 80   region checksum rules, BI-IBAN, BI-PAN
    spans += region_rules(text)                # priority 60
    spans += builtin_rules(text)               # priority 40
    spans += user_word_rules(folded)           # priority 30   whole-word option
    spans += user_regex_rules(text)            # priority 20
    spans = resolve_overlaps(spans)            # longest span wins, ties by priority, then by rule id
    out = text
    for s in sorted(spans, reverse=True):      # replace right to left so offsets stay valid
        if s.action == "redact": out = out[:s.start] + token(s.category, text[s.start:s.end]) + out[s.end:]
    return ScanResult(text=out, findings=[(rule_id, source, category, start, end, token_or_none)])
```
- Findings store rule id, source (`header_seed`, `builtin`, `region`, `user`), category and offsets, **never** the matched text.
- Global `pii.action = "flag"` turns every redaction into a flag, only when the environment allows it (`pii.allow_flag_only`); a rule with `action = "flag"` always flags.
- Seeds exist only in memory for the run.
- Checksums: NIF weights 9 to 2 on the first 8 digits, check = 11 minus (sum mod 11), 0 if the result is 10 or 11; NIB check = 98 minus ((first 19 digits times 100) mod 97); IBAN move first four characters to the end, convert letters to numbers (A=10), value mod 97 equals 1; Luhn for card numbers.
- Unsafe user regex (nested quantifiers, back-references, over length) is rejected at load; each accepted regex is test-run in a separate process with a 50 ms limit against adversarial 256-character strings (`E-PII-RULE-UNSAFE`). Residual risk: RISK-10.

### 4.6 Validation (M6)
| Check | Rule | Outcome |
|-------|------|---------|
| Headings | normalised (NFC, trimmed, case-folded) equality with `profile.columns` in order | `E-LAYOUT-HEADER-MISMATCH` |
| Currency | file `currency_code` equals configured currency | `E-CURRENCY-MISMATCH` |
| Data rows | at least one; no empty row between data rows | `E-LAYOUT-NO-DATA`, `E-LAYOUT-GAP` |
| Reconciliation | for consecutive rows in `row_order`: balance equals previous balance plus amount | `W-RECON-MISMATCH` (count) or reject |
| Period | movement date inside the statement period | `W-PERIOD-OUTSIDE` or reject |

### 4.7 Header block (M4)
For each `[label_row, value_row]` pair read the cells by column. Normalise each label (NFC, trimmed, case-folded), look it up in `header_block.labels`. Unknown label: `W-LAYOUT-UNKNOWN-LABEL`. Any label in `required` missing: `E-LAYOUT-MISSING-LABEL`. Identifier fields go to the hasher and to scanner seeds; money fields go to the money parser; free text (`branch_name`, `product_name`) goes through the scanner.

## 5. Database schema

SQLite dialect shown. PostgreSQL differences: `INTEGER` becomes `BIGINT` for money and ids, `TEXT` timestamps become `TIMESTAMPTZ`, ISO dates become `DATE`, `AUTOINCREMENT` becomes `GENERATED ALWAYS AS IDENTITY`, append-only is enforced with `REVOKE UPDATE, DELETE` instead of triggers, and CHECK constraints are identical.

```sql
-- 0001_core.sql
CREATE TABLE schema_migration (
  version    TEXT PRIMARY KEY,
  checksum   TEXT NOT NULL,
  applied_at TEXT NOT NULL
);

CREATE TABLE extract_run (
  run_id            TEXT PRIMARY KEY,                 -- UUID v4
  started_at        TEXT NOT NULL,                    -- UTC ISO 8601
  finished_at       TEXT,
  environment       TEXT NOT NULL CHECK (environment IN ('dev','test','staging','prod')),
  app_version       TEXT NOT NULL,
  profile_id        TEXT NOT NULL,
  profile_version   TEXT NOT NULL,
  region_code       TEXT NOT NULL CHECK (length(region_code) = 2 AND region_code = upper(region_code)),
  currency_code     TEXT NOT NULL CHECK (length(currency_code) = 3 AND currency_code = upper(currency_code)),
  settings_digest   TEXT NOT NULL,                    -- sha256 of effective non-secret settings
  hmac_key_id       TEXT NOT NULL,
  input_file_sha256 TEXT NOT NULL,
  input_file_name   TEXT NOT NULL,                    -- base name only, passed through the PII scanner
  status            TEXT NOT NULL CHECK (status IN ('RUNNING','COMPLETED','REJECTED','FAILED','DUPLICATE')),
  reason_code       TEXT,
  rows_read         INTEGER,
  rows_loaded       INTEGER,
  warnings          INTEGER,
  pii_findings      INTEGER
);

CREATE TABLE statement (
  statement_id           TEXT PRIMARY KEY,
  run_id                 TEXT NOT NULL REFERENCES extract_run(run_id),
  region_code            TEXT NOT NULL,
  currency_code          TEXT NOT NULL,
  account_hash           TEXT NOT NULL,               -- HMAC, hex
  holder_hash            TEXT NOT NULL,
  hmac_key_id            TEXT NOT NULL,
  branch_name            TEXT,                        -- scanned
  product_name           TEXT,                        -- scanned
  period_from            TEXT NOT NULL,               -- ISO date
  period_to              TEXT NOT NULL,
  queried_at             TEXT,                        -- local time text
  source_timezone        TEXT,
  ledger_balance_minor        INTEGER,
  overdraft_limit_minor       INTEGER,
  unavailable_balance_minor   INTEGER,
  reserved_balance_minor      INTEGER,
  authorised_balance_minor    INTEGER,
  available_balance_minor     INTEGER,
  UNIQUE (account_hash, period_from, period_to, currency_code) -- created by 0001; removed by 0003
);

CREATE TABLE statement_transaction (
  transaction_id       INTEGER PRIMARY KEY AUTOINCREMENT,
  statement_id         TEXT NOT NULL REFERENCES statement(statement_id),
  row_no               INTEGER NOT NULL,              -- sheet row number
  movement_date        TEXT NOT NULL,                 -- source heading DATA MOV.
  value_date           TEXT NOT NULL,                 -- DATA VALOR
  description          TEXT NOT NULL,                 -- DESCRIÇÃO, scrubbed
  amount_minor         INTEGER NOT NULL,              -- IMPORTÂNCIA
  ledger_balance_minor INTEGER NOT NULL,              -- SALDO CONTABILÍSTICO
  pii_flag             INTEGER NOT NULL DEFAULT 0 CHECK (pii_flag IN (0,1)),
  row_fingerprint      TEXT NOT NULL,
  UNIQUE (statement_id, row_no)
);
CREATE INDEX ix_txn_statement ON statement_transaction(statement_id);
CREATE INDEX ix_txn_movement_date ON statement_transaction(movement_date);
CREATE INDEX ix_txn_fingerprint ON statement_transaction(row_fingerprint);

CREATE TABLE pii_finding (
  finding_id     INTEGER PRIMARY KEY AUTOINCREMENT,
  statement_id   TEXT NOT NULL REFERENCES statement(statement_id),
  transaction_id INTEGER REFERENCES statement_transaction(transaction_id),  -- NULL for header-block fields
  field_name     TEXT NOT NULL,
  rule_id        TEXT NOT NULL,
  rule_source    TEXT NOT NULL CHECK (rule_source IN ('builtin','region','header_seed','user')),
  category       TEXT NOT NULL,
  span_start     INTEGER NOT NULL,
  span_end       INTEGER NOT NULL,
  action         TEXT NOT NULL CHECK (action IN ('redact','flag')),
  token          TEXT                                  -- replacement token, NULL when flag only
);
CREATE INDEX ix_finding_statement ON pii_finding(statement_id);
CREATE INDEX ix_finding_rule ON pii_finding(rule_id);

CREATE TABLE source_heading_map (
  profile_id      TEXT NOT NULL,
  canonical_field TEXT NOT NULL,
  source_heading  TEXT NOT NULL,
  ordinal         INTEGER NOT NULL,
  PRIMARY KEY (profile_id, canonical_field)
);

CREATE TABLE audit_event (
  seq         INTEGER PRIMARY KEY AUTOINCREMENT,
  event_ts    TEXT NOT NULL,
  run_id      TEXT,
  actor       TEXT NOT NULL,
  event_type  TEXT NOT NULL,
  detail_json TEXT NOT NULL,                           -- allow-listed keys only
  prev_hash   TEXT NOT NULL,
  event_hash  TEXT NOT NULL
);
CREATE TRIGGER audit_no_update BEFORE UPDATE ON audit_event
BEGIN SELECT RAISE(ABORT, 'audit_event is append-only'); END;
CREATE TRIGGER audit_no_delete BEFORE DELETE ON audit_event
BEGIN SELECT RAISE(ABORT, 'audit_event is append-only'); END;

-- 0002_view_pt_montepio_v1.sql  (static SQL for the shipped profile, no dynamic DDL)
CREATE VIEW v_transaction_pt_montepio_v1 AS
SELECT statement_id,
       movement_date        AS "DATA MOV.",
       value_date           AS "DATA VALOR",
       description          AS "DESCRIÇÃO",
       amount_minor         AS "IMPORTÂNCIA",          -- minor units (cents), see D-01
       ledger_balance_minor AS "SALDO CONTABILÍSTICO"  -- minor units
FROM statement_transaction;
```

| Table | Primary key | Foreign keys | Unique | Indexes |
|-------|-------------|--------------|--------|---------|
| extract_run | run_id | none | none | none |
| statement | statement_id | run_id | account_hash, period_from, period_to, currency_code | via unique |
| statement_transaction | transaction_id | statement_id | statement_id, row_no | statement, movement_date, fingerprint |
| pii_finding | finding_id | statement_id, transaction_id | none | statement, rule |
| source_heading_map | profile_id, canonical_field | none | none | none |
| audit_event | seq | none (run_id is informational) | none | none |

Migrations: numbered SQL files per dialect, checksum recorded in `schema_migration`; the application refuses to run if the database version differs from the expected one (`E-DB-SCHEMA`). Migrations run only under the migrator role.

## 6. Sequence diagram (one successful run and the currency-mismatch branch)

```mermaid
sequenceDiagram
    autonumber
    actor Op as Operator
    participant CLI as ExtractOrchestrator
    participant SET as SettingsLoader
    participant CTX as SourceContext
    participant RD as WorkbookReader
    participant PRS as Parsers
    participant PRV as Hasher and Scanner
    participant VAL as Validator
    participant REP as Repository
    participant AUD as AuditLogger
    Op->>CLI: bse extract file
    CLI->>SET: load layered settings
    SET-->>CLI: Settings or E-CFG error
    CLI->>CTX: build from region, currency, profile
    CTX-->>CLI: SourceContext or E-CFG error
    CLI->>AUD: RUN_STARTED
    CLI->>RD: guard and open file
    RD-->>CLI: cell rows
    CLI->>PRS: parse header block and table with locale
    PRS-->>CLI: typed statement and rows
    CLI->>VAL: check headings and currency
    alt currency differs
        VAL-->>CLI: E-CURRENCY-MISMATCH
        CLI->>AUD: RUN_REJECTED
        CLI-->>Op: file quarantined, code only
    else currency matches
        CLI->>PRV: hash identifiers
        CLI->>PRV: scan descriptions
        PRV-->>CLI: scrubbed text and findings
        CLI->>VAL: reconcile and period check
        CLI->>REP: begin, insert, commit
        REP-->>CLI: ok
        CLI->>AUD: RUN_COMPLETED
        CLI-->>Op: summary without PII
    end
```

## 7. Audit chain (M8)
```
event_hash = HMAC_SHA256(audit_key, prev_hash || 0x1F || canonical_json(event_ts, run_id, actor, event_type, detail))
first event: prev_hash = 64 zeros
verify_chain(): recompute from seq 1; return the first seq where the stored hash differs, or 0
```
- `detail` accepts only these keys: `code`, `env`, `profile_id`, `profile_version`, `region`, `currency`, `rows_read`, `rows_loaded`, `warnings`, `pii_findings`, `settings_digest`, `file_sha256`, `status`. Any other key is dropped and counted.
- Event types: `RUN_STARTED`, `RUN_COMPLETED`, `RUN_REJECTED`, `RUN_FAILED`, `RUN_DUPLICATE`, `RUN_DRY`, `SETTINGS_CHANGED` (digest differs from the previous run), `MIGRATION_APPLIED`.
- Anchoring the latest hash outside the database is recommended (RISK-08).

## 8. Error and warning codes

| Code | Stage | Class | Quarantine file | CLI exit |
|------|-------|-------|-----------------|----------|
| E-CFG-MISSING, E-CFG-UNKNOWN-KEY, E-CFG-NOT-ALLOWED, E-CFG-FILE-PERMS | settings | reject | no | 2 |
| E-CFG-REGION-UNSUPPORTED, E-CFG-CURRENCY-UNKNOWN, E-CFG-PROFILE-MISMATCH, E-CFG-LOCALE-AMBIGUOUS | context | reject | no | 2 |
| E-KEY-MISSING, E-KEY-WEAK | keys | reject | no | 2 |
| E-FILE-PATH, E-FILE-FORMAT, E-FILE-TOO-LARGE, E-FILE-STRUCTURE, E-FILE-MACRO, E-FILE-LINKS | guard | reject | yes | 3 |
| E-LAYOUT-HEADER-MISMATCH, E-LAYOUT-MISSING-LABEL, E-LAYOUT-GAP, E-LAYOUT-NO-DATA | parse | reject | yes | 3 |
| E-PARSE-MONEY, E-PARSE-PRECISION, E-PARSE-DATE, E-PARSE-DATE-TIME, E-PARSE-TOO-LONG | parse | reject | yes | 3 |
| E-CURRENCY-MISMATCH | validate | reject | yes | 3 |
| E-RECON, E-PERIOD (only when set to reject) | validate | reject | yes | 3 |
| E-PII-RULE-INVALID, E-PII-RULE-UNSAFE | rules load | reject | no | 2 |
| E-DB-CONNECT, E-DB-WRITE, E-DB-SCHEMA | persistence | fail | no | 4 |
| W-CFG-UNUSUAL-CURRENCY, W-RECON-MISMATCH, W-PERIOD-OUTSIDE, W-LAYOUT-UNKNOWN-LABEL, W-PARSE-NUMERIC-CELL, W-PII-FLAG-ONLY | various | warning | no | 0 |
| DUPLICATE (not an error) | load | skip | no | 0 |

Messages contain the code and counts only; no cell values.

## 9. Command-line interface

| Command | Purpose |
|---------|---------|
| `bse extract <file> [--dry-run] [--env NAME]` | Run one extract (file must be inside the inbox) |
| `bse settings validate` | Validate layers, source context and rules; print code only |
| `bse settings show` | Print effective non-secret settings (keys never printed) |
| `bse audit verify` | Recompute the audit chain |
| `bse db migrate` | Apply migrations (migrator role only) |
| `bse keys init --env dev` | Create a random dev key file, mode 600, outside the repository |

No command accepts a secret on the command line (it would appear in process listings and shell history).

## 10. Test plan

| ID | Test | Covers |
|----|------|--------|
| T-01 | Template-like synthetic file loads 1 statement and 24 rows | AC-01, FR-04 |
| T-02 | Plaintext holder name and account number absent from database file, logs and summary | AC-02, SEC-09 |
| T-03 | Money parser table in 4.3, property test: parse then format round trip | AC-03, AC-09 |
| T-04 | Currency `USD` against an `EUR` file is rejected and quarantined | AC-04 |
| T-05 | Unsupported region, unknown currency, region not in profile each rejected with the specific code | AC-05, FR-02 |
| T-06 | Description with valid NIF, invalid NIF, IBAN, card number, e-mail, postcode, and header-seeded name | AC-06, FR-08 |
| T-07 | A new word added to the user rules file is detected without code change | AC-07 |
| T-08 | Same file twice gives DUPLICATE and one statement | AC-08 |
| T-09 | Audit event altered by hand, `bse audit verify` reports the first broken seq; UPDATE and DELETE blocked | AC-10 |
| T-10 | User settings containing a forbidden key (for example `database.path`) rejected | SEC-10 |
| T-11 | Hostile workbooks: renamed `.xlsm`, external link, zip bomb, 1,000,000 rows, symbolic link, path with `..` | SEC-04, SEC-05 |
| T-12 | Description containing SQL metacharacters stored literally | SEC-06 |
| T-13 | Failure injected after half the rows: nothing persisted | FR-16 |
| T-14 | Missing or short key fails before any file is read | SEC-02 |
| T-15 | Unsafe regex in user rules rejected within 50 ms limit | SEC-13 |
| T-16 | Environment name not referenced in business logic (static search) | FR-14 |
| T-17 | Dependency vulnerability scan and lock-file hash check pass | SEC-15 |
| T-18 | Heading renamed or reordered in the file rejected | FR-03 |

Fixtures are synthetic: invented names, accounts and amounts; checksum examples use public test numbers (section header note).

## 11. Implementation status and deviations (added 2026-11-27)

Code: `application/` (version 0.1.0). Tests: 63 tests with Python `unittest`, all passing on 2026-11-27 in the development sandbox (pytest was not installed). A run on the real template loaded 1 statement and 24 transactions, 0 warnings.

| Area | Status |
|------|--------|
| SQLite adapter, migrations, audit chain, settings layers, region and currency context, parsers, hasher, PII scanner, input guard, CLI | Implemented and tested |
| PostgreSQL adapter and `migrations/postgres` | **Written, untested** (no psycopg, no server). `audit_event.event_ts` stays TEXT so the HMAC input round-trips. |
| `requirements.lock` with hashes, pip-audit, bandit | Not done (no network) |

Deviations from sections 1 to 10 (each one is a review target):

| # | Deviation | Reason |
|---|-----------|--------|
| 1 | Orchestration lives in `pipeline.py`; `cli.py` only parses commands | Smaller, testable units |
| 2 | Checksum rules in region packs carry a `kind` field (`nif`, `nib`) | The rule needs to know which validator to use |
| 3 | New codes: `E-PARSE-CONTROL-CHAR`, `E-INTERNAL` (exit 1), exit code 5 for a broken audit chain | Needed during implementation |
| 4 | Tab, line feed and carriage return are allowed in cells; other control characters are rejected | Real exports may contain line breaks |
| 5 | Date-format rule: year-first (ISO) formats are exempt from the `day_first` check | `%Y-%m-%d` is unambiguous |
| 6 | Settings errors before the database and keys are available are reported on stderr but cannot be written to the audit table; context errors (region, currency, profile) are audited when keys and database are usable | The audit key is needed to write an event |
| 7 | `--user-settings PATH` option added (a path, not a secret); `BSE_ENV` or `--env` is required, no default | Avoid accidental use of the wrong environment |
| 8 | The environment file may set `files.archive`; `after_success` accepts `keep`, `delete`, `archive` | Needed for decision D-04 |
| 9 | Postgres connections must use `verify-full` unless the host is localhost with `sslmode = disable` | Enforces SEC-08 without testing the environment name |
| 10 | Locale overrides in user settings are rejected unless the profile sets `allow_locale_override = true`, and then only decimal and thousands separators may be overridden | SEC-10 |
| 11 | With the shipped EUR-only profile, setting `currency = "USD"` fails earlier with `E-CFG-PROFILE-MISMATCH`; `E-CURRENCY-MISMATCH` occurs when the **file** says another currency than the setting (see SRS AC-04) | Both checks exist; which fires first depends on the profile |
| 12 | `PT-PHONE` also matches company tax numbers that begin with 9, because they look like mobile numbers (RISK-18) | Redacting a real phone number is judged worse than redacting a company number |
| 13 | Repository layout (2026-11-29): code in `application/`, SQL migrations in `database/migrations/<dialect>/` found through the repository-relative path or `BSE_MIGRATIONS_DIR`, not packaged inside `bse` | Separate application and database folders (P-010) |

## Addendum: reporting and budget modules
| Module | Responsibility |
|---|---|
| `categories` | Category tree and its CRUD. |
| `budget` | Budget import, per-item sharing, totals by tree. |
| `mapping` | Keyword rules, vendor master, unmatched round trip. |
| `summary` | Rolling summary as data, independent of the spreadsheet. |
| `period_sheet`, `report_workbook` | Render the data into the workbook. |

Tables and calculation rules: [categorisation_and_budget.md](categorisation_and_budget.md). Migrations: `0006`-`0011`.

| Module (added later) | Responsibility |
|---|---|
| `bank` | Resolve the bank name and hash it as the transaction source. |
| `headings` | Period heading on every report tab. |
| `report_check` | Reconcile a report's totals with its own transaction rows. |

Migration `0012` adds the transaction source. Tests: `application/tests` (unit), `application/integration_tests`
(command workflow and Selenium).

`backup` copies the SQLite database (checked with `quick_check`) before changing commands and watched files. PostgreSQL is
not covered.

`history` records budget versions and rebuilds past budgets (migration `0013`): see [budget_versioning.md](budget_versioning.md).

Statement intake, account registration (migration `0014`): [statement_intake.md](statement_intake.md).
