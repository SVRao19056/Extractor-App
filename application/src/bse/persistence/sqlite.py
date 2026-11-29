"""SQLite adapter for development (ADR-03). File and folder are owner-only."""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path

from ..errors import BseError
from .base import Repository


class SqliteRepository(Repository):
    dialect = "sqlite"
    ph = "?"

    def __init__(self, path: str):
        self._path = Path(os.path.expanduser(path))
        self._conn: sqlite3.Connection | None = None

    def connect(self) -> None:
        try:
            self._path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            if not self._path.exists():
                os.close(os.open(self._path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            self._conn = sqlite3.connect(self._path, isolation_level=None)  # explicit transactions
            self._conn.execute("PRAGMA foreign_keys = ON")
        except (OSError, sqlite3.Error):
            raise BseError("E-DB-CONNECT", "cannot open the SQLite database") from None

    def close(self) -> None:
        if self._conn:
            self._conn.close()
            self._conn = None

    def _execute(self, sql, params=()):
        try:
            cur = self._conn.execute(sql, params)
            return cur.fetchall()
        except sqlite3.IntegrityError:
            raise BseError("E-DB-WRITE", "constraint violation") from None
        except sqlite3.Error as exc:
            raise BseError("E-DB-WRITE", type(exc).__name__) from None

    def _insert_id(self, sql, params, id_col):
        try:
            return self._conn.execute(sql, params).lastrowid
        except sqlite3.Error as exc:
            raise BseError("E-DB-WRITE", type(exc).__name__) from None

    def _script(self, sql):
        try:
            self._conn.executescript(sql)
        except sqlite3.Error as exc:
            raise BseError("E-DB-SCHEMA", f"migration failed ({type(exc).__name__})") from None

    def _ignore_insert(self, table, cols):
        return f"INSERT OR IGNORE INTO {table} ({','.join(cols)}) VALUES ({','.join(['?'] * len(cols))})"

    def begin(self):
        self._execute("BEGIN IMMEDIATE")

    def commit(self):
        self._execute("COMMIT")

    def rollback(self):
        try:
            self._conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
