# application: the bse Bank Statement Extract agent (version 0.1.0)

The **Extract** step of an ETL pipeline. Reads one bank statement workbook (`.xlsx`), hashes identifiers with a keyed
one-way hash, scans the description for PII, and loads statements, transactions and findings into a database.
Design documents: `../docs/design/`. Requirements history: `../docs/prompts/`. Development audit trail: `../docs/audit_trail/`.

No AI model is used at run time. Standard library plus `openpyxl` and `defusedxml` (PostgreSQL also needs `psycopg`).

SQL migrations live in `../database/migrations/`. Developer shortcuts are in `../scripts/` (see the repository README).

The application now also maintains personal budget items and budget income against persisted major/minor categories. Budget entries support add/change/delete operations and can be used as the reference for monthly and rolling income/expenditure summaries.

Generated `.xlsx` reports can be placed under the configured reports location:

```bash
python3 -m bse report place generated-report.xlsx
```

The default development location is `~/bse/reports/bse`. Naming is automatic: `MMM.xlsx` for the first report in a month, `MMM-DD.xlsx` for a later day/run sequence, and `MMM-DD_##.xlsx` for subsequent runs on the same day. Configure `[reports] directory` and `folder` in `settings/*.toml`.

To generate a database-backed workbook from a compatible statement template:

```bash
python3 -m bse report generate --template /path/to/template.xlsx
```

Generated summary values are materialized in Python from database data rather than spreadsheet formulas. Generated reports remove legacy annotation blocks and apply thin dark-grey borders across each tab's used range.

The rolling summary uses three subcolumns per category: current-period expense, budget minus current expense, and cumulative year-to-date budget remaining. Variance cells are populated from database values and statically colored green for a remaining budget/excess and red for a deficit; no Excel formulas calculate these values.

Income categories with no budget (for example Lucy Deposit and Satin Deposit) use only Current and YTD columns. Expense totals include debit transactions only, income totals include matching credit transactions only, and currency formatting is applied to the summary's numeric cells.

The rolling first tab includes Tax, Satin Expense, US Related and Entertainment with the same database-backed subcolumn and variance behavior as other expense categories. Rolling widths follow the attached sample layout.

Shared-budget values are persisted per major/minor category in `budget_category.shared_budget_minor`. The report's `Category Expense Breakdown` sheet stores the shared value in a wrapped `Shared / Budget` column, and a non-zero shared value overrides item-derived monthly budget when calculating the rolling income/expenditure report.

Monthly-budget rows show the monthly budget in the `Budgeted` subcolumn and `N/A` in the other subcolumns. Income categories show `N/A` in the monthly-budget row. Total-till-date expense rows show total expense, cumulative budget and cumulative budget remaining in their three subcolumns.

## Quick start (development, SQLite)
```bash
cd application && export PYTHONPATH=src            # or: pip install -e .
python3 -m bse keys init --env dev         # writes ~/.config/bse/dev.env (mode 600); keys are never printed
source ~/.config/bse/dev.env               # sets BSE_ENV, BSE_HMAC_KEY, BSE_HMAC_KEY_ID, BSE_AUDIT_KEY

mkdir -p ~/.config/bse ~/bse/inbox
cp user/user_settings.toml.example ~/.config/bse/user_settings.toml   # region, currency, profile
chmod 600 ~/.config/bse/user_settings.toml
# optional: cp user/pii_rules.user.toml.example ~/.config/bse/pii_rules.user.toml && chmod 600 ... (and set rules_file)

python3 -m bse settings validate           # checks settings, region, currency, profile and PII rules
python3 -m bse db migrate                  # creates ~/.local/share/bse/dev.sqlite3 (mode 600)
cp statement.xlsx ~/bse/inbox/
python3 -m bse extract statement.xlsx --dry-run
python3 -m bse extract statement.xlsx
python3 -m bse watch                    # foreground watcher; Ctrl+C to stop
python3 -m bse audit verify
```
Exit codes: 0 ok (including DUPLICATE), 1 internal, 2 settings or keys, 3 file rejected (quarantined), 4 database, 5 audit chain broken.

## Source region and currency (user settings)
`user_settings.toml` section `[source]` selects `region` (ISO 3166-1), `currency` (ISO 4217) and layout `profile`.
The shipped profile is `pt_montepio_v1` (Portugal, EUR). A new region or bank needs files only:
`regions/<CC>.toml`, `profiles/<id>.toml`, and a row in `reference/currencies.toml`. See `tests/test_pipeline.py::test_second_profile_other_region_and_currency`.

## Environments
`settings/{dev,test,staging,prod}.toml` hold the per-environment values; secrets come only from environment variables.
Select with `--env` or `BSE_ENV` (there is no default). The `user_settings.toml` layer can change only the allow-listed keys.
Set `[watcher].poll_seconds` per environment (valid range 1–3600 seconds); it defaults to 5 seconds for local development.
The watcher waits for two unchanged scans, processes files sequentially, and routes SUCCESS/NO_ACTION to `files.archive`
and FAILURE to `files.errors`. See `../deployment_checklist.md` before deploying or changing environment paths.

## Tests
```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v     # 77 tests; synthetic data, 2 platform-specific skips
PYTHONPATH=src coverage run -m unittest tests/test_identity.py
coverage report -m
```

## Budget maintenance

List persisted categories:

```bash
python3 -m bse budget categories list
```

Maintain budget items and income:

```bash
python3 -m bse budget item list
python3 -m bse budget item add --description Groceries --major Grocery --minor Grocery --frequency Monthly --amount 200
python3 -m bse budget item change 1 --amount 225
python3 -m bse budget item delete 1

python3 -m bse budget income list
python3 -m bse budget income add --description "Main income" --amount 1810
```

The identity modules use a separate 95% coverage gate. See `../docs/identity_security.md` and
the development-only test structure in `../ui/dev_identity_test.html`.

## Status and known gaps
- Verified on 2026-11-27 in the development sandbox: unit and end-to-end tests, and a run on the real template (24 rows).
- **PostgreSQL adapter and migrations are untested** (no psycopg or server available). Treat as a reviewed template.
- No `requirements.lock` yet (no network to generate hashes). Create it with a hash-pinning tool before any release.
- Open decisions D-01 to D-06: `../documentation/06_flaw_and_security_register.md`.

## Temporary identity development UI

The loopback-only identity test server is separate from the BSE CLI:

```powershell
$env:PYTHONPATH="application/src"
python -m bse.identity_devserver
```

Open `http://127.0.0.1:8765/`. It uses in-memory users and synthetic loopback geolocation, provides
registration and read-only profile confirmation, and supports TOTP sign-in for development testing.
It is not persistent, not an executable production UI, and must not be exposed outside loopback.
