# Extraction App

## Executive summary

Extraction App is a secure first step in a planned budgeting solution: it takes bank statement workbooks and turns the relevant statement and transaction information into a consistent, reusable data format for reporting and analysis. It can run once for a selected statement or monitor an inbox folder for statements to process.

The app is designed to reduce manual handling, keep customer and personal information protected, and provide an auditable record of each processing run. Personal identifiers are converted with a controlled one-way process, personal data in transaction descriptions is identified, and data is loaded only after validation checks pass. Region and currency settings are configurable. No AI model is used to process customer data.

Current budgeting/reporting additions include persisted major/minor categories, editable budget items and income, monthly income/expenditure and rolling statement summaries, and Excel report placement with configurable report directories. Reports are named `MMM.xlsx`, `MMM-DD.xlsx`, or `MMM-DD_##.xlsx` so repeated runs do not overwrite earlier output.

## Usage Instructions
- [User manual home (Setup & Execution Order)](docs/user_manual/user_manual_home.md): step-by-step setup and documentation index
  - [User settings & local secret storage](docs/user_manual/user-settings-recommendations.md): external paths, `user_settings.yaml`, custom PII rules, and OS vaults
  - [Core CLI & workflow manual](docs/user_manual/user-manual.md): loading statements and updating data
    - [Unmatched items](docs/user_manual/user-manual.md#unmatched-items)
    - [Budget updates](docs/user_manual/user-manual.md#budget-updates)
    - [Tracking processed, errors and quarantine](docs/user_manual/user-manual.md#tracking-a-file)


## Leadership resources

- [Presentation - Management overview](docs/presentation/Bank_Statement_Extract_Agent_Overview.pptx) - business overview, scope, benefits, security considerations and next steps.
- [High-Level Design (HLD)](docs/design/03_HLD.md) - architecture, major components and how the solution supports the requirements.

## Repository layout

| Folder | Contents | Status |
|--------|----------|--------|
| `application/` | Python package `bse`, settings, layout profiles, region packs, budget/report features and tests | Working (v0.1.0) |
| `database/` | SQL migrations (SQLite and PostgreSQL), PostgreSQL roles template | SQLite tested; PostgreSQL **untested** |
| `ui/` | Plan and security rules for a future local UI | **No UI built yet** |
| `docs/` | Design and security review set, deployment checklist, prompts, audit trail and presentation | Maintained |
| `docs/presentation/` | Management overview deck (13 slides, speaker notes; figures are illustrative assumptions) | Written |
| `docs/prompts/`, `docs/audit_trail/` | Every request word for word; dated log of work and decisions | Maintained |
| `scripts/` | Local developer scripts | See below |

## Memory Safety & Quality Gates

All middleware and backend code is verified against automated static and runtime memory-safety checks across **Linux, macOS, and Windows**:

* **Cross-Platform Leak Regression:** [`application/tests/test_middleware_memory.py`](application/tests/test_middleware_memory.py) enforces `tracemalloc` heap-growth ceilings across repeated request cycles.
* **Static Leak Prevention:** `python scripts/bse_local.py lint` blocks unclosed files (`SIM115`), mutable defaults (`B006`), method-level `lru_cache` leaks (`B019`), global state mutations (`PLW0603`), and unsafe `async` patterns (`ASYNC`).
* **Automated CI Matrix:** [`.github/workflows/memory-quality-gate.yml`](.github/workflows/memory-quality-gate.yml) runs all quality gates across Ubuntu, macOS, and Windows on every PR and branch push, uploading `tracemalloc` and `memray` flamegraph artifacts on failure.

For full test specifications, local profiling commands, and CI workflow details, see **[`docs/memory_safety.md`](docs/memory_safety.md)** (and the documentation index in **User manual: [docs/user_manual/user_manual_home.md](../docs/user_manual/user_manual_home.md).**).


## Local developer testing

Needs Python 3.11 or newer. The scripts work on macOS, Linux and Windows (`python scripts/devtool.py ...`).

```bash
python3 scripts/devtool.py test      # unit and end-to-end tests (synthetic data only; platform-specific skips)
python3 scripts/devtool.py smoke     # isolated end-to-end run with a synthetic statement in a throw-away home folder
python3 scripts/devtool.py check     # compile check, tests, and bandit / pip-audit when installed
python3 scripts/devtool.py setup     # optional: create .venv and install the package (needs network)
python3 scripts/devtool.py init      # dev keys, user settings from the example, database migration
python3 scripts/devtool.py bse extract statement.xlsx --dry-run     # run the CLI with your dev keys loaded
python3 scripts/devtool.py bse watch                               # foreground inbox watcher (Ctrl+C to stop)
python3 scripts/devtool.py bse report place report.xlsx           # place a report under the configured BSE reports folder
python3 scripts/devtool.py reset --yes                                # delete the dev database
```
Shell shortcuts: `scripts/test.sh`, `scripts/smoke.sh`, `scripts/dev.sh <command>`.

Use **synthetic files** for testing. Real statements belong only where the design allows (see `docs/design/06_flaw_and_security_register.md`, SEC-12).

Deployment configuration and pre-release steps, including environment-specific watcher polling and folder/database/key settings, are in [`docs/deployment_checklist.md`](docs/deployment_checklist.md).

## Project conventions

When a change relates to audit-trail entries:
- Include the affected entry IDs in the commit message body (for example, `Audit entries: 65-67`).
- Record the implementation commit's short SHA in the corresponding audit entry. Since the SHA is known only after committing, make a separate follow-up commit for that audit-log reference; do not amend the implementation commit.
- Keep each commit focused on the changes represented by its referenced entries.

Release records: [features](docs/features/README.md), [enhancements](docs/enhancements/README.md), [defects](docs/defects/README.md) and [releases](docs/releases/README.md).

## Security notes
- Hashing and dependency rules: [docs/security_policy.md](docs/security_policy.md).
- Secrets come only from environment variables; `.gitignore` excludes settings, word lists, keys and databases.
- `user_settings.toml` and the PII word list must be owner-only (mode 600) and are never committed.
- Review the register for open items before any release: PostgreSQL tests, dependency lock and scan, independent security review, privacy-law review.

## Publishing to GitHub
GitHub repository names cannot contain spaces, so "Extraction App" becomes `Extraction-App`. Keep it **private** (the design set lists open risks).
```bash
cd Extraction-App
git init -b main && git add -A && git status        # check that no keys, databases or user settings are listed
git commit -m "Initial commit: application, database, ui placeholder, docs, scripts"
gh repo create Extraction-App --private --source . --push      # with the GitHub CLI
# or create an empty private repository on github.com, then:
#   git remote add origin git@github.com:<you>/Extraction-App.git && git push -u origin main
```

