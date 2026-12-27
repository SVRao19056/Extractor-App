# Software Versions and Dependency Register

| Item | Value |
|------|-------|
| Document set version | 0.2.0-design |
| Verified on | 2026-11-27 |
| Environment used for verification | Development sandbox: Linux 6.18 (glibc 2.39, Ubuntu 24 userland), no network access |
| Purpose | Let a reviewer see exactly which tool versions the design assumes, and compare them with later releases and later security fixes |

> **What this register does and does not claim.** Versions below were read from the sandbox on the date above. **No vulnerability or advisory lookup was possible** (network disabled), so this register makes no statement that these versions are free of known flaws. Section 6 lists the checks to run, and section 7 is the log in which fixes adopted later are recorded.

## 1. How the versions were read
```
python3 --version ; python3 -c "import sqlite3; print(sqlite3.sqlite_version)"
python3 -c "import ssl; print(ssl.OPENSSL_VERSION)"
pip show openpyxl defusedxml et_xmlfile ;  python3 -c "import lxml.etree as e; print(e.LXML_VERSION, e.LIBXML_VERSION)"
python3 -c "import openpyxl.xml as x; print(x.DEFUSEDXML)"
mmdc --version ; node --version
```

## 2. Runtime components integrated (verified installed)

| Component | Version | Role in `bse` | Hard dependency | Security relevance |
|-----------|---------|---------------|-----------------|--------------------|
| CPython | 3.12.3 | Runtime; project floor is 3.11 because `tomllib` was added in 3.11 | yes | Interpreter and standard library fixes arrive through releases |
| `sqlite3` module / SQLite library | SQLite 3.45.1 | Development database (ADR-03) | yes (dev) | Library version comes from the OS build, so it differs between machines |
| `hashlib`, `hmac`, `secrets`, `unicodedata`, `re`, `zipfile`, `zoneinfo`, `tomllib` | part of Python 3.12.3 | Hashing, key handling, normalisation, patterns, zip inspection, time zones, settings | yes | `hmac.compare_digest` for comparisons; `re` has no timeout (RISK-10) |
| OpenSSL (linked by this Python build) | 3.0.13 | Backs `hashlib` and `hmac` | indirect | Version depends on how Python was built |
| openpyxl | 3.1.5 | Reads `.xlsx` (read-only mode) (M3) | yes | Parses untrusted XML inside a zip |
| et_xmlfile | 2.0.0 | Required by openpyxl | yes (transitive) | Streaming XML writer; pin it anyway |
| defusedxml | 0.7.1 | Hardens XML parsing; openpyxl uses it when installed. Verified here: `openpyxl.xml.DEFUSEDXML` is `True`. | **yes, by this design** (SEC-04), although openpyxl lists it as optional | Application asserts the flag at start-up and refuses to run otherwise |
| lxml | 6.1.3 (bundles libxml2 2.14.6) | Optional faster XML parser that openpyxl uses if present | **no**; decide once and apply to every environment | Native library: larger attack surface and separate advisories. If installed, pin it; if not, parsing falls back to the standard library. Parsing behaviour must be identical in all environments |

## 3. Runtime components planned (not installed in the sandbox)

| Component | Version | Role | Note |
|-----------|---------|------|------|
| PostgreSQL server | to be chosen when Testing is built | Testing, Staging, Production database (ADR-03) | Use a vendor-supported major version; record minor version here |
| psycopg (version 3) | to be pinned at implementation | PostgreSQL driver in `persistence/postgres.py` | Binary wheels bundle libpq: record libpq version too |
| `tzdata` package | to be pinned if the host has no system time-zone database | Supplies `Europe/Lisbon` for `zoneinfo` | Needed on Windows hosts |

## 4. Development, test and security tooling

| Tool | Version | Status | Role |
|------|---------|--------|------|
| Mermaid CLI (`mmdc`) | 11.16.0 | verified installed | Validates every diagram in this documentation |
| Node.js | v22.23.5 | verified installed | Runtime for Mermaid CLI |
| `unittest` (standard library, Python 3.12.3) | part of Python | used | Test runner for the 63 tests in `bse/tests` (pytest was not installed and could not be fetched) |
| pip-audit | to be pinned | not installed | Known-vulnerability scan of the lock file (SEC-15) |
| bandit | to be pinned | not installed | Static security checks on Python code |
| ruff | to be pinned | not installed | Lint and formatting |
| Hash-pinned lock tool (for example pip-tools or uv) | to be pinned | not installed | Produces `requirements.lock` with hashes (SEC-15). `application/requirements.lock` generated with uv on 2026-12-27; vulnerability scan still not done |
| CycloneDX or SPDX generator | to be pinned | not installed | Machine-readable bill of materials for each release |

## 5. Present in the sandbox but deliberately **not** used

| Package | Version seen | Reason it is excluded from `bse` |
|---------|--------------|----------------------------------|
| pandas | 3.0.6 | Not needed to read rows or load a database; large dependency tree (NFR-02) |
| PyYAML | 6.0.3 | Settings use TOML (standard library); avoids a second parser |
| cryptography | 50.0.2 | `hmac` and `hashlib` are sufficient for HMAC-SHA-256 |

## 6. Update and verification policy
1. **Pin everything** in a lock file with hashes; install with hash checking (SEC-15).
2. **Scan** the lock file with a vulnerability scanner before each release and on a schedule; record the result in section 7.
3. **Do not upgrade silently:** an upgrade of Python, openpyxl, defusedxml, lxml, SQLite or the PostgreSQL driver is a change that re-runs tests T-03, T-06, T-11, T-12 and T-17 (LLD section 10).
4. **Re-test triggers** (behaviour this design relies on):
   - `openpyxl.xml.DEFUSEDXML` stays `True` when defusedxml is installed
   - `load_workbook(read_only=True, data_only=True, keep_links=False)` still behaves as in LLD 4.2
   - `strptime` format handling and `unicodedata` normalisation forms
   - `hmac.compare_digest` and HMAC-SHA-256 output (test vectors in the test suite)
   - SQLite CHECK constraint and trigger behaviour; PostgreSQL `REVOKE` semantics
5. **Environment parity:** record Python, SQLite, PostgreSQL, driver and OpenSSL versions per environment in the table below; differences between environments are findings.
6. **Supported-version check:** confirm the interpreter and database major versions are still receiving security fixes from their vendors' published schedules.

### 6.1 Versions per environment (fill in when each environment exists)

| Component | Dev (sandbox, 2026-11-27) | Testing | Staging | Production |
|-----------|---------------------------|---------|---------|------------|
| Python | 3.12.3 | | | |
| SQLite library | 3.45.1 | n/a | n/a | n/a |
| PostgreSQL server | n/a | | | |
| psycopg / libpq | n/a | | | |
| openpyxl | 3.1.5 | | | |
| defusedxml | 0.7.1 | | | |
| lxml | 6.1.3 (installed, optional) | | | |
| OpenSSL (Python build) | 3.0.13 | | | |

## 7. Security-relevant update log (append-only)

| Date | Component | Version before | Version after | Reason or advisory reference | Tests re-run | Recorded by |
|------|-----------|----------------|---------------|------------------------------|--------------|-------------|
| 2026-11-27 | all | none | baseline in section 2 | Baseline recorded; no advisory lookup possible | none | documentation |
| 2026-11-27 | bse 0.1.0 | n/a | declares `openpyxl`, `defusedxml` (unpinned in `pyproject.toml`); optional `psycopg[binary]` | First implementation; versions in section 2 are those the 63 tests passed with | `bse/tests` all | implementation |
