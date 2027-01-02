"""PostgreSQL adapter for Testing, Staging and Production (ADR-03).

UNTESTED: psycopg and a PostgreSQL server were not available when this was written (see
documentation/05_software_versions.md). Treat as a reviewed template until the Testing environment exists.
"""

from __future__ import annotations

import os
from contextlib import suppress
from datetime import date

try:
    import psycopg
except ImportError:
    psycopg = None

from ..errors import BseError
from .base import TXN_COLS, Repository, validate_sql_identifier, validate_sql_identifiers

_DATE_COLS = {"period_from", "period_to", "movement_date", "value_date"}
CONNECT_TIMEOUT_SECONDS = 10  # Bound each PostgreSQL connection attempt.
ISO_DATE_LENGTH = 10  # ISO-8601 date strings contain ten characters.


class PostgresRepository(Repository):
    dialect = "postgres"
    ph = "%s"

    def __init__(self, cfg: dict, environ=None):
        self._cfg = cfg
        self._environ = os.environ if environ is None else environ
        self._conn = None

    def connect(self) -> None:
        if psycopg is None:
            raise BseError("E-DB-CONNECT", "psycopg is not installed") from None
        c = self._cfg
        try:
            self._conn = psycopg.connect(
                host=c["host"],
                port=c.get("port", 5432),
                dbname=c["dbname"],
                user=c["user"],
                password=self._environ.get("BSE_DB_PASSWORD"),
                sslmode=c.get("sslmode", "verify-full"),
                sslrootcert=c.get("sslrootcert"),
                autocommit=True,
                connect_timeout=CONNECT_TIMEOUT_SECONDS,
            )
        except Exception as exc:  # noqa: BLE001 - driver messages can echo connection details
            raise BseError("E-DB-CONNECT", type(exc).__name__) from None

    def close(self) -> None:
        if self._conn:
            self._conn.close()
            self._conn = None

    @staticmethod
    def _adapt(params):
        return tuple(
            date.fromisoformat(p)
            if isinstance(p, str)
            and len(p) == ISO_DATE_LENGTH
            and p[4] == "-"
            and p[7] == "-"
            and p.replace("-", "").isdigit()
            else p
            for p in params
        )

    def _execute(self, sql, params=()):
        try:
            cur = self._conn.execute(sql, params)
            return cur.fetchall() if cur.description else []
        except Exception as exc:  # noqa: BLE001
            raise BseError("E-DB-WRITE", type(exc).__name__) from None

    def _insert(self, table, cols, data):
        safe_table = validate_sql_identifier(table)
        safe_cols = validate_sql_identifiers(cols)
        marks = ",".join([self.ph] * len(safe_cols))
        vals = tuple(
            date.fromisoformat(data[c]) if c in _DATE_COLS and data.get(c) else data.get(c)
            for c in safe_cols
        )
        self._execute(f"INSERT INTO {safe_table} ({','.join(safe_cols)}) VALUES ({marks})", vals)

    def insert_transaction(self, data):
        safe_cols = validate_sql_identifiers(TXN_COLS)
        marks = ",".join([self.ph] * len(safe_cols))
        vals = tuple(
            date.fromisoformat(data[c]) if c in _DATE_COLS else data.get(c) for c in safe_cols
        )
        rows = self._execute(
            f"INSERT INTO statement_transaction ({','.join(safe_cols)}) VALUES ({marks}) "
            "RETURNING transaction_id",
            vals,
        )
        return rows[0][0]

    def _insert_id(self, sql, params, id_col):  # not used: insert_transaction is overridden
        raise NotImplementedError

    def statement_data_exists(
        self, account_hash, period_from, period_to, currency, row_fingerprints
    ):
        return super().statement_data_exists(
            account_hash,
            date.fromisoformat(period_from),
            date.fromisoformat(period_to),
            currency,
            row_fingerprints,
        )

    def transaction_keys(self, account_hash, period_from, period_to, currency):
        return super().transaction_keys(
            account_hash, date.fromisoformat(period_from), date.fromisoformat(period_to), currency
        )

    def _script(self, sql):
        try:
            self._conn.execute(sql)
        except Exception as exc:  # noqa: BLE001
            raise BseError("E-DB-SCHEMA", f"migration failed ({type(exc).__name__})") from None

    def _ignore_insert(self, table, cols):
        safe_table = validate_sql_identifier(table)
        safe_cols = validate_sql_identifiers(cols)
        return (
            f"INSERT INTO {safe_table} ({','.join(safe_cols)}) VALUES ({','.join(['%s'] * len(safe_cols))}) "
            "ON CONFLICT DO NOTHING"
        )

    def begin(self):
        self._execute("BEGIN")

    def commit(self):
        self._execute("COMMIT")

    def rollback(self):
        with suppress(Exception):
            self._conn.execute("ROLLBACK")
