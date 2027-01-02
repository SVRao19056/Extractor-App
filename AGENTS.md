# Agent change policy

For every application change in this repository:

- **Never commit to, push to, or merge directly into `main`.** Create or switch to a dedicated
  feature branch before making any change. Deliver changes only through a pull request, and
  never use force-push or direct remote writes to bypass required review/CI.
- When multiple PRs are queued, process them serially. Wait for the active PR to merge and for
  `main` to be updated before starting or publishing the next PR. Base every subsequent feature
  branch on updated `main`, and merge/rebase it onto latest `main` before review or CI.
- Before any PR is created, pushed for review, or marked ready, merge the latest `main` into the
  current feature branch and resolve all conflicts. Repeat this immediately before final review
  when `main` advances. Never deliver a stale branch.
- For every pull request, add or update a detailed report under `docs/fixes/` that records:
  1. the PR number/link;
  2. the affected audit-entry number(s);
  3. the prompt-entry ID(s) that requested the change;
  4. every code-review recommendation and the corresponding fix;
  5. affected files;
  6. validation commands and measured results;
  7. whether the PR adds a database migration.
- Apply this traceability requirement to every PR, including documentation-only and governance
  PRs. The report must contain no PII or secret values.
- Every PR title must include the linked prompt-entry ID in the form `[P-XXX]`.
- Every PR description must explicitly reference the audit chain with the affected audit-entry
  number(s), and must link the corresponding prompt entry and fix report.
- Before creating or updating a PR, verify that the prompt entry and audit-entry references exist
  in `docs/prompts/` and `docs/audit_trail/audit_log.md`.
- Add or update focused tests that cover the changed behavior and meaningful edge cases.
- Run the relevant application test suite after each change.
- Run coverage for the application after the change and report measured results.
- Do not report success until the relevant tests and coverage command complete successfully.
- Apply this policy to all applications in this repository, not only the application being edited.

## Named constants and no-magic-literals policy

- Never introduce unexplained numeric or string literals as runtime constants in production or
  test code. Give every non-obvious constant an intuitive module-level name.
- Place a short purpose comment beside every module-level constant, describing why the value
  exists and how it is used.
- When a constant is shared across modules or represents a global policy/configuration value,
  place it in a dedicated constants module and provide the corresponding purpose comment there.
  Import the named constant rather than duplicating or redefining it.
- Literal values that are syntactic protocol markers, delimiters, or trivial local format
  values may remain inline only when their meaning is self-evident. If they are security,
  cryptographic, policy, protocol, sizing, TTL, or business values, they must be named.
- Run Ruff and fix every warning; do not suppress a no-magic-literals violation with an inline
  exception or per-file ignore.

## Usage Instructions
- [User manual home (Setup & Execution Order)](docs/user_manual/user_manual_home.md): step-by-step setup and documentation index
  - [User settings & local secret storage](docs/user_manual/user-settings-recommendations.md): external paths, `user_settings.yaml`, custom PII rules, and OS vaults
  - [Core CLI & workflow manual](docs/user_manual/user-manual.md): loading statements and updating data
    - [Unmatched items](docs/user_manual/user-manual.md#unmatched-items)
    - [Budget updates](docs/user_manual/user-manual.md#budget-updates)
    - [Tracking processed, errors and quarantine](docs/user_manual/user-manual.md#tracking-a-file)

## Test isolation and verification gates

- **Deterministic teardown:** Every `setUp()` or `setUpClass()` that opens a database connection, allocates state, or creates temporary files must register cleanup via `self.addCleanup()` (or `addClassCleanup()`) so teardown runs deterministically even if setup fails midway.
- **Warnings as errors:** Tests must never pass with runtime warnings. Run test suites with warnings treated as fatal errors (`-W error` or `warnings.simplefilter("error")`), specifically failing on `ResourceWarning` and `DeprecationWarning`.
- **Integration boundary tests:** Unit tests with mocked I/O are not enough for persistence layers. Any change to database, filesystem, or network code must include an integration test that exercises the real resource lifecycle (`open -> read/write -> close`) against an ephemeral target (such as `:memory:` or a temporary directory).
- **Mandatory pre-completion check:** Before reporting success, run the verification suite with resource tracing and strict warnings enabled:

  ```bash
  python3 -X tracemalloc -W error scripts/devtool.py check
  ```

  Before reporting completion, every application change must also run all applicable Windows
  virtual-environment gates from the repository root:

  ```powershell
  .venv/Scripts/python.exe scripts/bse_local.py test
  .venv/Scripts/python.exe scripts/bse_local.py lint
  ..\bse-venv\Scripts\python.exe -m ruff check --select SIM115,B006,B019,PLW0603,ASYNC --verbose .
  .venv/Scripts/python.exe scripts/bse_local.py integration
  ```

  Run the full Ruff code-quality suite and fix every violation, including warnings:

  ```powershell
  .venv/Scripts/python.exe -m ruff check .
  .venv/Scripts/python.exe -m ruff format --check .
  ```

  When `bse_local.py lint` or the explicit leak-rule command reports a violation, fix the
  underlying resource/state lifecycle issue; do not suppress or exclude the diagnostic.
  Run the relevant memory regression tests, including
  `application/tests/test_middleware_memory.py` and any focused leak/resource test for code
  changed by the task. Run `scripts/bse_local.py memray` when it is supported or when the task
  changes resource ownership, background work, network clients, database handles, or temporary
  files. Record the exact commands and results in the task report.

  Every new or refactored Python source/test file must begin with an NDOC module docstring
  declaring `File:`, `Module:`, `Purpose:`, `Inputs:`, and `Outputs:`. Every public class,
  method, and function must have an NDOC-style docstring specifying `Purpose:`, `Inputs:`,
  `Outputs:`, and applicable `Raises:` or `Side Effects:`. Run documentation coverage and
  fix NDOC violations before completion.

  Integration tests are mandatory for every database, filesystem, network, HTTP, persistence,
  or resource-lifecycle change. They must exercise the real resource lifecycle
  (`open -> read/write -> close`) or real transport boundary against an ephemeral target and
  must be run in addition to unit tests.

  Do not report a task complete if any `ResourceWarning` or unclosed handle appears.
## Memory Safety & Quality Gates

All middleware and backend code is verified against automated static and runtime memory-safety checks across **Linux, macOS, and Windows**:

* **Cross-Platform Leak Regression:** [`application/tests/test_middleware_memory.py`](application/tests/test_middleware_memory.py) enforces `tracemalloc` heap-growth ceilings across repeated request cycles.
* **Static Leak Prevention:** `python scripts/bse_local.py lint` blocks unclosed files (`SIM115`), mutable defaults (`B006`), method-level `lru_cache` leaks (`B019`), global state mutations (`PLW0603`), and unsafe `async` patterns (`ASYNC`).
* **Automated CI Matrix:** [`.github/workflows/memory-quality-gate.yml`](.github/workflows/memory-quality-gate.yml) runs all quality gates across Ubuntu, macOS, and Windows on every PR and branch push, uploading `tracemalloc` and `memray` flamegraph artifacts on failure.

For full test specifications, local profiling commands, and CI workflow details, see **[`docs/memory_safety.md`](docs/memory_safety.md)**.

## Security notes
For full test specifications, local profiling commands, and CI workflow details, see **[`docs/memory_safety.md`](docs/memory_safety.md)** (and the user manual index in **[`docs/user_manual/user_manual_home.md`](docs/user_manual/user_manual_home.md)**).

- Memory safety rules, leak regression tests, and CI quality gates: [docs/memory_safety.md](docs/memory_safety.md).

## Commit messages

- Start the subject of every commit containing Claude's work with `Claude : ` (for example
  `Claude : Verify report totals before reporting success`).
- Follow it with a blank line and a short plain-language summary of what changed.
- Add the matching rows to `docs/audit_trail/audit_log.md` in the same commit.
- When an agent commits autonomously, end the message with these trailer lines, after a blank line:

  ```text
  Platform: <tool or application the agent runs in>, <operating system>
  Model: <model name and version> (<model ID>)
  ```

- State the platform and model that actually made the commit, as reported by the running tool. Never copy them
  from an earlier commit or guess; write `unknown` for anything the tool does not report.
- If the model is not Claude, do not use the `Claude : ` prefix; start the subject with that model's name instead.

## Database backups

- Back up the database before any change to its data or schema, and tell the user where the copy is.
- `bse` commands that change data do this themselves. Before anything else that can change it (direct SQL, a
  script, a restore), run `python scripts/bse_local.py db backup` first and stop if it fails.
- Take the same care with any new command or migration: route it through `backup_database`.
- The app keeps the newest `database.backup_retain` backups (per environment, default 10) and deletes older ones.
  Otherwise never delete a backup, and never restore one, without the user's approval.

## Delivering changes

- Never commit or push directly to `main`.
- Put each change on its own branch from an up-to-date `main`, and merge it only through a pull request.
- Say in the pull request if it includes a database migration.
- After every merged pull request, pull `main` and make sure the database was backed up (`database backup:` line).
  The `post-merge` hook does this; if it is not enabled or failed, run `python scripts/bse_local.py db backup`
  before running the new code.

## Release records and releases

- Every pull request adds its rows to `docs/features/README.md`, `docs/enhancements/README.md` or
  `docs/defects/README.md`, naming who proposed or reported it and the agent that did the work. Keep the columns,
  never reuse an ID, and set `Status` to `Merged` for work the pull request delivers.
- Release with `python scripts/release.py create <environment> --push`; labels are `<environment>-<YYYYMMDD>-<NN>`.
  Never release without the user's request, and never change or delete a release branch.

## Security policy

- Follow `docs/security_policy.md` for hashing and dependencies. Do not weaken `test_security_policy.py` or add an
  exception without the user's approval.
## Additional checks added by author  to avoid poor code quality like memory leaks due to database connections not closed.

## 1. Strict Resource Lifecycle & Deterministic Cleanup
- **Zero-Leak Mandate:** Never rely on Python's garbage collector (`__del__`) to close file handles, sockets, HTTP sessions, or database connections.
- **SQLite Connections:** Never use `with sqlite3.connect(...) as conn:` alone, as it only manages transactions and leaves the connection open. Always wrap connections in `contextlib.closing()` or an explicit `try...finally: conn.close()` block.
- **Explicit Ownership:** Any class that instantiates a stateful resource (e.g., DB connection, background thread, temp file) MUST implement `__enter__`/`__exit__` or a deterministic `.close()` method.

### 2. NUnit-Style Test Isolation & Lifecycle Enforcement
Treat all test suites with NUnit-level lifecycle strictness:
- **Deterministic TearDown (`[TearDown]` / `[OneTimeTearDown]`):** Every `setUp()` or `setUpClass()` that allocates state, temp directories, or connections MUST have a corresponding `tearDown()` or `tearDownClass()` registered via `self.addCleanup()` to guarantee execution even if setup fails midway.
- **Warnings as Errors:** Tests must never pass with runtime warnings. All test runs must execute with warnings treated as fatal errors (`-W error` or `warnings.simplefilter("error")`), specifically failing builds on `ResourceWarning` and `DeprecationWarning`.
- **Integration Boundary Verification:** Unit tests with mocked I/O are insufficient for persistence layers. Any change to database, filesystem, or network code MUST include an integration test that exercises the real resource lifecycle (open -> read/write -> close) against an ephemeral target (e.g., `:memory:` or `tmp_path`).

### 3. Mandatory Pre-Commit Verification Gate
Before concluding any task, you MUST run the full verification suite with resource tracing enabled:
`python3 -X tracemalloc -W error scripts/devtool.py check`
Do not report a task complete if any `ResourceWarning` or unclosed handle appears in stdout/stderr.

---
## LedgerAegis (ledger-aegis-etl) Domain & Cryptographic Standards

### 1. Audited Libraries & Dependency Policy
- Strictly use audited production dependencies declared in pyproject.toml: openpyxl, defusedxml, argon2-cffi, cryptography, psycopg (PostgreSQL), and aegis-pqc-iam>=0.1.0.
- Never introduce unpinned transitive packages or parse untrusted XML without defusedxml.

### 2. Untrusted Spreadsheet (.xlsx) Ingestion Hardening
- XXE & Entity Expansion Defense: Always sanitize XML payloads via defusedxml before or alongside openpyxl parsing; never parse untrusted .xlsx files with standard-library xml.etree.ElementTree.
- Stream & Handle Closure: Open workbooks in read_only=True mode where feasible and always close workbook handles deterministically inside a try...finally: wb.close() block.
- Unicode Boundary Canonicalization: Normalize extracted cell strings with Unicode NFKC and strip invisible/control characters before PII scanning or database insertion.

### 3. Keyed-Hash PII & Config-Driven PII Scanner
- Deterministic Keyed Hashing (HMAC-SHA384): Anonymize PII fields (account numbers, IBANs, SSNs/tax IDs, full names, phone numbers, emails) using domain-separated HMAC-SHA384 (cryptography.hazmat.primitives.hmac.HMAC) keyed with a 32-byte secret pepper loaded strictly from environment/vault—never use unsalted SHA-256 or MD5.
- Config-Driven Scanner Rules: Load PII column names, regex patterns, and action policies (HASH, REDACT, DROP, PASS) from declarative configuration files (YAML, TOML, or JSON) validated at startup; fail closed if a configured PII rule is malformed or missing a secret key.
- Zero-PII Logs & Audit Trails: Never write raw PII cell values, account numbers, or secret peppers into application logs, exception tracebacks, or docs/audit_trail/audit_log.md.

### 4. Automated Static, Security & Coverage Gates
- Every pull request must pass all quality gates with >= 95% line and branch coverage ([tool.coverage.report] fail_under = 95) and zero runtime warnings:
  ruff check .
  ruff format --check .
  mypy src tests
  bandit -c pyproject.toml -r src
  pip-audit --skip-editable
  python -X tracemalloc -W error -m pytest --cov=ledger_aegis_etl --cov-branch --cov-report=term-missing

## 5. NDOC Module & Symbol Documentation Policy
- **Mandatory File Headers:** Every new or modified Python source and test file under `application/src/` and `application/tests/` MUST begin with a module docstring declaring `File:`, `Module:`, `Purpose:`, `Inputs:`, and `Outputs:`.
- **Public Symbol Docstrings:** Every public class, method, and function MUST include an NDOC-style docstring specifying `Purpose:`, `Inputs:`, and `Outputs:` (and `Raises:` / `Side Effects:` where applicable).
- **Zero-PII in Docstrings:** Never include real PII, internal hostnames, or API tokens in docstring examples.
- **Automated Documentation Gate:** Documentation coverage and docstring syntax must pass in CI/devtool checks:
  ```bash
  interrogate -v --fail-under 95 application/src
  ruff check --select D application/src/bse/identity
  ```

## Self-Documenting Test Files: 
Every test file, fixture, and test function must include concise # comments describing the scenario being tested, the expected memory ceiling, and the leak vector being guarded against.

## Security & Cryptographic Hygiene Invariants

- **CSPRNG Only (No stdlib `random`) [SEC-MED-02]:** Never import `random` in `src/bse/`; always use `secrets` or `secrets.SystemRandom()` for tokens, nonces, and retry backoff jitter.
- **SQL Identifier Allowlist [SEC-HIGH-01]:** Never interpolate rau variables into SQL table or column names; always validate with `validate_sql_identifier()` or `validate_sql_identifiers()`.
- **Deterministic Resource Cleanup [SEC-MED-04]:** Always open spreadsheets with `read_only=True, keep_links=False` when possible and close deterministically with `contextlib.closing(wb)`.
- **Regression Gate:** All new security invariants must be enforced by inspection or AST tests in `application/tests/test_security_invariants.py`.
## Linting & Formatting Enforcement (Ruff)
- **Automated Gate:** `python -X tracemalloc -W error scripts/devtool.py check` executes `ruff check --config application/pyproject.toml application scripts` alongside compilation and tests. Any Ruff error or warning blocks commit/PR completion.
- **Zero-Ignore Policy for New & Touched Files:** Any newly created or refactored Python file must have **zero** exemptions (`= []`) in `application/pyproject.toml` under `[tool.ruff.lint.per-file-ignores]`. Do not add new rule codes to `per-file-ignores`.
- **Mandatory Code Structure Rules:**
  - **Top-level imports only (`PLC0415`, `I001`):** Place all imports at the top of the file sorted by Ruff, and import submodules directly (`from bse import cli` instead of `import bse.cli as cli`, `PLR0402`).
  - **Small, focused functions (`PLR0915`, `PLR0912`, `PLR0913`):** Keep functions and test methods at `<= 50` statements, `<= 12` branches, and `<= 5` parameters.
  - **No magic literals (`PLR2004`):** Extract non-trivial numbers and strings into named constants (`UPPER_SNAKE_CASE` at module level, `lower_snake_case` locally).
  - **Explicit safety flags (`B905`, `PLW1510`):** Always pass `strict=` to `zip()` and `check=` to `subprocess.run()`.
