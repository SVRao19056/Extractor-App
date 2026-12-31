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

Generated summary values are materialized in Python from database data rather than spreadsheet formulas. Generated reports apply thin dark-grey borders across each tab's used range, except `Conversion Ranges`, which keeps the template's styling.

The rolling summary uses two subcolumns per category: current-period amount and cumulative year-to-date budget remaining. The itemised monthly budget is listed below the table (row 11 or later) with item description and monthly amounts in euros and dollars.

Category columns come only from the `category` table; minor categories roll up through their parents. Load both, with the budget items of each yearly plan, using `python3 -m bse budget import <budget workbook>` (replaces them). Tables are found by column headings. Only inputs are stored; monthly, yearly, daily, dollar, percentage and shared figures are computed. Dollars = euros x the plan's mean USD-per-EUR rate, rounded up per item. `report generate --plan <name>` selects a plan. `bse mapping exclude <category>` leaves a category out of the shared total.

Categories form one tree in the `category` table (parent reference, any depth). Maintain it with `python3 -m bse category list|add|rename|move|delete`; run `report generate` afterwards. The monthly budget shows one row per category, totalled from its items and branches; roots are the report columns. `budget import` refuses to overwrite existing categories without `--replace`. For a UI, call `bse.categories` and `bse.summary.rolling_summary`; the workbook writer only renders that data.

Keyword rules (`bse rule list|set|delete`) override the vendor master. Shared budgets come from per-category defaults and per-item settings (`bse share list|item|category`). Design: `docs/design/categorisation_and_budget.md`.

The period tab is headed with the dates of the selected transactions, and `report generate` stops if none are loaded. In the monthly budget, open a major category with its `+` button to see the categories below it.

## Report verification and integration tests
`report generate` reconciles each report's totals with its transaction rows and reports success only if they agree;
otherwise it exits with code 1 and renames the file `<name>-FAILED.xlsx`. `report verify <file>` checks an existing report.

`python scripts/bse_local.py integration` runs the command workflow and Selenium tests
(first: `python -m pip install -r application/requirements-integration.txt`).

## Database backups
After every merged pull request: enable the hook once with `git config core.hooksPath scripts/git-hooks`. Each
`git pull` on `main` that brings in changes then backs up the database. It does not run for `git pull --rebase`, and it
replaces any hooks in `.git/hooks`.

Before `extract`, `watch`, `db migrate` and any command that edits mappings, categories, rules, sharing or the budget,
the SQLite database is copied to the `backups` folder beside it. If the copy fails, nothing is changed.
`python scripts/bse_local.py db backup` takes one on demand. To restore, stop the watcher and copy the chosen file over
the database (back up the current one first). Backups hold your financial data. Only the newest 10 are
kept; change `backup_retain` under `database:` in `application/settings/<environment>.yaml` (1 to 1000).

## Budget history
Every budget change is versioned. A report with `--from`/`--to` uses the budget in effect then and adds a
`Budget History` tab; `--budget current` uses today's. Commands: `bse budget version list`, `show <id>`,
`effective <id> <date>`. Design: `docs/design/budget_versioning.md`.

## Naming the bank of a statement
`extract` and `watch` ask for the bank of each statement; the answer must match a name under `banks.names` (three tries).
With one name, Enter accepts it. `--bank` skips the question. Without a terminal, the only configured bank is used. A
statement the watcher cannot match stays in the inbox until it changes or the watcher restarts.

## Bank folders and registered accounts
Register each new account once with `bse bank enrol "<file>"`, then drop statements in `<inbox>/<bank name>/`.
`bse bank list` and `bse bank remove <hash>` manage registrations. See `docs/design/statement_intake.md`.

## Dependencies
`python -m pip install --require-hashes -r application/requirements.lock` (from the repository root). Rules: `docs/security_policy.md`.

User manual: [docs/README.md](../docs/README.md).

## Bank onboarding
`bse bank onboard <statement> --bank <name> --region XX --currency XXX --profile <id>`; see `docs/design/bank_onboarding.md`.

## Configuration format
Settings, layouts, region packs and word rules are YAML. TOML files from earlier versions are still read;
`bse settings convert` rewrites your settings. Only `true` and `false` are booleans; duplicate keys and aliases are refused.

## Quick start (development, SQLite)
```bash
cd application && export PYTHONPATH=src            # or: pip install -e .
python3 -m bse keys init --env dev         # writes ~/.config/bse/dev.env (mode 600); keys are never printed
source ~/.config/bse/dev.env               # sets BSE_ENV, BSE_HMAC_KEY, BSE_HMAC_KEY_ID, BSE_AUDIT_KEY

mkdir -p ~/.config/bse ~/bse/inbox
cp user/user_settings.yaml.example ~/.config/bse/user_settings.yaml   # region, currency, profile
chmod 600 ~/.config/bse/user_settings.yaml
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
`user_settings.yaml` section `source:` selects `region` (ISO 3166-1), `currency` (ISO 4217) and layout `profile`.
The shipped profile is `pt_montepio_v1` (Portugal, EUR). A new region or bank needs files only:
`regions/<CC>.yaml`, `profiles/<id>.yaml`, and a row in `reference/currencies.yaml`. See `tests/test_pipeline.py::test_second_profile_other_region_and_currency`.

## Environments
`settings/{dev,test,staging,prod}.yaml` hold the per-environment values; secrets come only from environment variables.
Select with `--env` or `BSE_ENV` (there is no default). The `user_settings.yaml` layer can change only the allow-listed keys.
Set `[watcher].poll_seconds` per environment (valid range 1–3600 seconds); it defaults to 5 seconds for local development.
The watcher waits for two unchanged scans, processes files sequentially, and routes SUCCESS/NO_ACTION to `files.archive`
and FAILURE to `files.errors`. See `../deployment_checklist.md` before deploying or changing environment paths.
Rejected files are renamed `<name>_<from>_to_<to>_<run-GUID>.xlsx.error` (`unknown-dates` when the statement period cannot be read).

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

## Vendor/category master and transaction table
```bash
python3 -m bse db migrate
python3 -m bse mapping seed "manual workbook.xlsx"      # once: Conversion Ranges, budgets, adjustments
python3 -m bse report generate --template "manual workbook.xlsx" --from 2026-11-24 --to 2026-12-06
```
Descriptions missing a vendor or category are written to `<report>-unmatched.xlsx`. Fill it in and drop it into
`<inbox>/unmatched_items/` (with `bse watch` running), or run `bse mapping import <file>`; then generate again.
Seeding again **replaces** the master, discarding corrections made since. Without `--from/--to` the period of the
latest loaded statement is used.
