# Defect Fix Report: `BUG-01` — SQLite Backup Timestamp Collision on Windows

- **Defect ID:** `BUG-01`
- **Severity:** Medium (Reliability / False-Negative Backup Failure)
- **Affected Component:** `application/src/bse/backup.py` (`backup_database`)
- **Related Test:** `application/tests/test_backup.py::BackupTests::test_only_the_newest_backups_are_kept`

---

## 1. Symptom
During full-suite test execution (`Ran 273 tests`) or rapid consecutive database writes on Windows, `backup_database()` intermittently raised:
```text
bse.errors.BseError: E-FILE-ACCESS: database backup failed; nothing was changed
```

## 2. Root Cause
1. `backup_database()` constructed target filenames using `datetime.now():%Y%m%d-%H%M%S-%f` and opened the file atomically with `os.O_CREAT | os.O_EXCL` to prevent overwriting existing backups.
2. On Windows, the default `datetime.now()` system clock updates at ~15.6 ms intervals (`1000 / 64` ms). When multiple backups are triggered within the same clock tick (such as rapid batch operations or `test_only_the_newest_backups_are_kept` running under full-suite CPU load), two calls produce the exact same microsecond timestamp string.
3. `os.open()` raised `FileExistsError` (a subclass of `OSError`), which `backup_database()` caught and translated into a fatal `E-FILE-ACCESS` error, aborting the caller's operation.

## 3. Resolution
Updated `backup_database()` in `application/src/bse/backup.py` to:
1. Retain atomic exclusive file creation (`os.O_CREAT | os.O_EXCL`) so existing backups are never overwritten.
2. Catch `FileExistsError` on the initial candidate filename and retry up to 99 times with a deterministic sequential suffix (`-<attempt>`, e.g., `db-20261231-180000-123456-n-1.sqlite3`).
3. Ensure compatibility with `_prune()`, whose regex (`-\d{8}-\d{6}-\d{6}-[a-z0-9-]+`) already matches hyphenated reason suffixes and sorts them chronologically.

## 4. Verification
- Executed `.venv/Scripts/python.exe scripts/bse_local.py lint` — **PASSED**.
- Executed `.venv/Scripts/python.exe scripts/bse_local.py test` — **All 273 tests PASSED** (`skipped=2`, `errors=0`, `failures=0`).
