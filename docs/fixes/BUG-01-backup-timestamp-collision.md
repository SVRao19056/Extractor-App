# Defect Fix Specification: BUG-01 - Windows SQLite Backup Timestamp Collision & Lexicographical Ordering

- **Defect ID:** `BUG-01`
- **Severity:** Medium (Reliability / Retention Ordering)
- **Affected File:** `application/src/bse/backup.py` (`backup_database`)

## Root Cause

1. **Same-Tick Timestamp Collision:** On Windows (~15.6 ms system clock resolution), consecutive calls to `backup_database()` within the same clock tick generated identical `%Y%m%d-%H%M%S-%f` filenames, raising `FileExistsError` under `os.O_CREAT | os.O_EXCL` and failing closed with `BseError("E-FILE-ACCESS")`.
2. **Lexicographical Prune Ordering Defect (10+ Same-Tick Backups):** Unpadded collision suffixes (`-1`, `-2`, …, `-10`, `-11`) sorted ASCII-lexicographically with `-10` and `-11` ahead of `-2` (`"...-n-10.sqlite3" < "...-n-2.sqlite3"`), causing `_prune()` to evict `-n-2` instead of `-n-1` when 10 or more backups occurred within a single clock tick.

## Solution Implemented

1. Added an atomic exclusive creation retry loop (`attempt` `0..99`) in `application/src/bse/backup.py` catching `FileExistsError` under `os.O_CREAT | os.O_EXCL`.
2. Zero-padded collision suffixes to 3 digits (`-{attempt:03d}`, producing `-001`, `-002`, …, `-010`, `-011`) so filenames sort in strict chronological ASCII order for both `_prune()` and `sorted(folder.glob(...))`.

## Verification

- Verified locally on Windows (`.venv`): `.venv/Scripts/python.exe scripts/bse_local.py lint` (0 warnings) and `.venv/Scripts/python.exe scripts/bse_local.py test` (`290 tests`, 0 failures, including `test_only_the_newest_backups_are_kept`).
