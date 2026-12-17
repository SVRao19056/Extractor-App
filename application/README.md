# application: the bse Bank Statement Extract agent (version 0.1.0)

The **Extract** step of an ETL pipeline. Reads one bank statement workbook (`.xlsx`), hashes identifiers with a keyed
one-way hash, scans the description for PII, and loads statements, transactions and findings into a database.
Design documents: `../docs/design/`. Requirements history: `../docs/prompts/`. Development audit trail: `../docs/audit_trail/`.

No AI model is used at run time. Standard library plus `openpyxl` and `defusedxml` (PostgreSQL also needs `psycopg`).

SQL migrations live in `../database/migrations/`. Developer shortcuts are in `../scripts/` (see the repository README).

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
