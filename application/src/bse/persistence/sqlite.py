"""SQLite adapter for development (ADR-03).

Provides a file-backed SQLite implementation of `Repository` with owner-only
directory/file permissions (0700/0600), explicit transaction control, foreign-key
enforcement, and deterministic connection lifecycle management.
"""

from __future__ import annotations

import contextlib
import os
import sqlite3
from pathlib import Path

from ..errors import BseError
from .base import Repository, validate_sql_identifier, validate_sql_identifiers


class SqliteRepository(Repository):
    """File-backed SQLite repository with explicit transaction and lifecycle control."""

    dialect = "sqlite"
    ph = "?"

    def __init__(self, path: str) -> None:
        """Initialize the repository with a target SQLite database file path."""
        self._path = Path(os.path.expanduser(path))
        self._conn: sqlite3.Connection | None = None

    def _require_conn(self) -> sqlite3.Connection:
        """Return the active SQLite connection or raise `BseError` if disconnected."""
        if self._conn is None:
            raise BseError("E-DB-CONNECT", "database is not connected")
        return self._conn

    def connect(self) -> None:
        """Open the SQLite database with 0700/0600 permissions and enable foreign keys."""
        self.close()
        conn: sqlite3.Connection | None = None
        try:
            self._path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            if not self._path.exists():
                os.close(os.open(self._path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            conn = sqlite3.connect(self._path, isolation_level=None)  # explicit transactions
            conn.execute("PRAGMA foreign_keys = ON")
            self._conn = conn
        except (OSError, sqlite3.Error):
            if conn is not None:
                conn.close()
            raise BseError("E-DB-CONNECT", "cannot open the SQLite database") from None

    def close(self) -> None:
        """Close the active SQLite connection if open and reset internal state."""
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def __enter__(self) -> SqliteRepository:
        """Enter the context manager, opening the database connection if needed."""
        if self._conn is None:
            self.connect()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        """Exit the context manager and deterministically close the database connection."""
        self.close()

    def _execute(self, sql: str, params=()):
        """Execute a parameterized SQL statement and return all fetched rows."""
        try:
            cur = self._require_conn().execute(sql, params)
            return cur.fetchall()
        except sqlite3.IntegrityError:
            raise BseError("E-DB-WRITE", "constraint violation") from None
        except sqlite3.Error as exc:
            raise BseError("E-DB-WRITE", type(exc).__name__) from None

    def _insert_id(self, sql: str, params, id_col: str) -> int:
        """Execute an INSERT statement and return the generated integer primary key."""
        try:
            row_id = self._require_conn().execute(sql, params).lastrowid
            if row_id is None:
                raise BseError("E-DB-WRITE", "insert did not return a row id")
            return row_id
        except sqlite3.Error as exc:
            raise BseError("E-DB-WRITE", type(exc).__name__) from None

    def _script(self, sql: str) -> None:
        """Execute a multi-statement SQL script for schema setup or migrations."""
        try:
            self._require_conn().executescript(sql)
        except sqlite3.Error as exc:
            raise BseError("E-DB-SCHEMA", f"migration failed ({type(exc).__name__})") from None

    def _ignore_insert(self, table: str, cols) -> str:
        """Build a SQLite `INSERT OR IGNORE` statement for the given table and columns."""
        safe_table = validate_sql_identifier(table)
        safe_cols = validate_sql_identifiers(cols)
        return f"INSERT OR IGNORE INTO {safe_table} ({','.join(safe_cols)}) VALUES ({','.join(['?'] * len(safe_cols))})"

    def begin(self) -> None:
        """Start an immediate write transaction."""
        self._execute("BEGIN IMMEDIATE")

    def commit(self) -> None:
        """Commit the current database transaction."""
        self._execute("COMMIT")

    def rollback(self) -> None:
        """Roll back the current transaction if connected, ignoring rollback errors."""
        if self._conn is None:
            return
        with contextlib.suppress(sqlite3.Error):
            self._conn.execute("ROLLBACK")
