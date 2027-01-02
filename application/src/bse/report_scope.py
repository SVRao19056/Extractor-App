"""Limit a report to one bank, and never add up two currencies: a filtered, temporary copy of the database."""

from __future__ import annotations

import contextlib
import sqlite3
import tempfile
from pathlib import Path


@contextlib.contextmanager
def scoped_database(
    database: Path, currency: str, source: str | None = None, only: str | None = None
):
    """Yields (database to report from, number of transactions left out, currency reported)."""
    with contextlib.closing(sqlite3.connect(database)) as con:
        rows = con.execute(
            "SELECT t.transaction_id,t.source,s.currency_code FROM statement_transaction t "
            "LEFT JOIN statement s ON s.statement_id=t.statement_id"
        ).fetchall()
    chosen = [r for r in rows if source is None or r[1] == source]
    currencies = {r[2] for r in chosen if r[2]}
    reported = only or (currencies.pop() if len(currencies) == 1 else currency)
    keep = {r[0] for r in chosen if r[2] in (None, reported)}
    if len(keep) == len(rows):
        yield Path(database), 0, reported
        return
    with tempfile.TemporaryDirectory(prefix="bse-scope-") as folder:
        target = Path(folder) / "scope.sqlite3"
        with (
            contextlib.closing(sqlite3.connect(database)) as original,
            contextlib.closing(sqlite3.connect(target)) as copy,
        ):
            original.backup(copy)
            copy.execute("PRAGMA foreign_keys = OFF")
            with copy:
                copy.executemany(
                    "DELETE FROM statement_transaction WHERE transaction_id=?",
                    [(r[0],) for r in rows if r[0] not in keep],
                )
        yield target, len(rows) - len(keep), reported
