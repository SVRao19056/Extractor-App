# Fix Specification: `HIGH-01` — Runtime SQL Identifier Allowlist Guard

## Overview
All SQL query values in `bse` are passed as parameterized query arguments (`?` in SQLite, `%s` in PostgreSQL). However, dynamic table and column names in generic repository and update helpers were interpolated via Python f-strings without runtime validation.

## Root Cause
If a future caller passes an unvalidated string as a `table`, `key_column`, or `column` parameter to `_insert()`, `_ignore_insert()`, or `_Rows.find()`, it could introduce SQL injection.

## Solution Implemented
1. Added `validate_sql_identifier()` and `validate_sql_identifiers()` in `application/src/bse/persistence/base.py`, enforcing `^[a-z_][a-z0-9_]*$` and failing closed with `BseError("E-DB-WRITE", "invalid SQL identifier")`.
2. Applied identifier validation across `Repository._insert`, `Repository.update_run`, `Repository.insert_transaction`, `SqliteRepository._ignore_insert`, `PostgresRepository._insert`, `PostgresRepository.insert_transaction`, `PostgresRepository._ignore_insert`, and `_Rows.find` / `_Rows.item` in `budget_updates.py`.

## Verification
- Unit tests and lint checks pass using `.venv`.
- Any non-snake_case or special character in a table/column identifier raises `BseError("E-DB-WRITE")` before reaching the database driver.
