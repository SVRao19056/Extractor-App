"""M7: repository interface and the shared SQL logic. Identifiers are constants, values are parameters (SEC-06)."""

from __future__ import annotations

import hashlib
import os
import re
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from pathlib import Path

from ..errors import BseError

RUN_COLS = (
    "run_id",
    "started_at",
    "finished_at",
    "environment",
    "app_version",
    "profile_id",
    "profile_version",
    "region_code",
    "currency_code",
    "settings_digest",
    "hmac_key_id",
    "input_file_sha256",
    "input_file_name",
    "status",
    "reason_code",
    "rows_read",
    "rows_loaded",
    "warnings",
    "pii_findings",
)
RUN_UPDATABLE = (
    "finished_at",
    "input_file_sha256",
    "input_file_name",
    "status",
    "reason_code",
    "rows_read",
    "rows_loaded",
    "warnings",
    "pii_findings",
)
STATEMENT_COLS = (
    "statement_id",
    "run_id",
    "region_code",
    "currency_code",
    "account_hash",
    "holder_hash",
    "hmac_key_id",
    "branch_name",
    "product_name",
    "period_from",
    "period_to",
    "queried_at",
    "source_timezone",
    "ledger_balance_minor",
    "overdraft_limit_minor",
    "unavailable_balance_minor",
    "reserved_balance_minor",
    "authorised_balance_minor",
    "available_balance_minor",
)
TXN_COLS = (
    "statement_id",
    "row_no",
    "movement_date",
    "value_date",
    "description",
    "amount_minor",
    "ledger_balance_minor",
    "pii_flag",
    "row_fingerprint",
    "source",
)
FINDING_COLS = (
    "statement_id",
    "transaction_id",
    "field_name",
    "rule_id",
    "rule_source",
    "category",
    "span_start",
    "span_end",
    "action",
    "token",
)
AUDIT_COLS = ("event_ts", "run_id", "actor", "event_type", "detail_json", "prev_hash", "event_hash")


_SQL_IDENT = re.compile(r"^[a-z_][a-z0-9_]*$")


def validate_sql_identifier(identifier: str) -> str:
    """Ensure a dynamic SQL table or column identifier matches strict snake_case rules."""
    if not isinstance(identifier, str) or not _SQL_IDENT.match(identifier):
        raise BseError("E-DB-WRITE", "invalid SQL identifier")
    return identifier


def validate_sql_identifiers(identifiers) -> tuple[str, ...]:
    """Validate an iterable of SQL identifiers and return them as a tuple."""
    return tuple(validate_sql_identifier(ident) for ident in identifiers)


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class Repository(ABC):
    dialect: str = ""
    ph: str = "?"

    # -- connection and schema -------------------------------------------------------------
    @abstractmethod
    def connect(self) -> None: ...
    @abstractmethod
    def close(self) -> None: ...
    @abstractmethod
    def _execute(self, sql: str, params: tuple = ()) -> list[tuple]: ...
    @abstractmethod
    def _insert_id(self, sql: str, params: tuple, id_col: str) -> int: ...
    @abstractmethod
    def begin(self) -> None: ...
    @abstractmethod
    def commit(self) -> None: ...
    @abstractmethod
    def rollback(self) -> None: ...
    @abstractmethod
    def _script(self, sql: str) -> None: ...

    def _migrations_dir(self) -> Path:
        """Migrations live in the repository's database/ folder, not in the Python package.
        BSE_MIGRATIONS_DIR overrides the location (trusted environment variable; checksums are recorded)."""
        override = os.environ.get("BSE_MIGRATIONS_DIR")
        root = (
            Path(override)
            if override
            else Path(__file__).resolve().parents[4] / "database" / "migrations"
        )
        d = root / self.dialect
        if not d.is_dir():
            raise BseError("E-DB-SCHEMA", "migrations folder not found (set BSE_MIGRATIONS_DIR)")
        return d

    def _migrations(self) -> list[tuple[str, str, str]]:
        out = []
        for f in sorted(self._migrations_dir().glob("*.sql")):
            text = f.read_text(encoding="utf-8")
            out.append((f.stem, hashlib.sha256(text.encode("utf-8")).hexdigest(), text))
        return out

    def migrate(self) -> list[str]:
        self._execute(
            "CREATE TABLE IF NOT EXISTS schema_migration (version TEXT PRIMARY KEY, "
            "checksum TEXT NOT NULL, applied_at TEXT NOT NULL)"
        )
        applied = {v: c for v, c in self._execute("SELECT version, checksum FROM schema_migration")}
        done = []
        for version, checksum, text in self._migrations():
            if version in applied:
                if applied[version] != checksum:
                    raise BseError(
                        "E-DB-SCHEMA", f"migration {version} changed after it was applied"
                    )
                continue
            self._script(text)
            self._execute(
                f"INSERT INTO schema_migration (version, checksum, applied_at) VALUES ({self.ph},{self.ph},{self.ph})",
                (version, checksum, utc_now()),
            )
            done.append(version)
        return done

    def check_schema(self) -> None:
        try:
            applied = {
                v: c for v, c in self._execute("SELECT version, checksum FROM schema_migration")
            }
        except BseError:
            raise BseError("E-DB-SCHEMA", "schema not initialised: run 'bse db migrate'") from None
        for version, checksum, _ in self._migrations():
            if applied.get(version) != checksum:
                raise BseError(
                    "E-DB-SCHEMA", f"migration {version} missing or changed: run 'bse db migrate'"
                )

    # -- shared statements -----------------------------------------------------------------
    def _insert(self, table: str, cols: tuple, data: dict) -> None:
        safe_table = validate_sql_identifier(table)
        safe_cols = validate_sql_identifiers(cols)
        marks = ",".join([self.ph] * len(safe_cols))
        self._execute(
            f"INSERT INTO {safe_table} ({','.join(safe_cols)}) VALUES ({marks})",
            tuple(data.get(c) for c in safe_cols),
        )

    def insert_run(self, run: dict) -> None:
        self._insert("extract_run", RUN_COLS, run)

    def update_run(self, run_id: str, **fields) -> None:
        cols = [validate_sql_identifier(c) for c in fields if c in RUN_UPDATABLE]
        if not cols:
            return
        sets = ",".join(f"{c}={self.ph}" for c in cols)
        self._execute(
            f"UPDATE extract_run SET {sets} WHERE run_id={self.ph}",
            tuple(fields[c] for c in cols) + (run_id,),
        )

    def statement_data_exists(
        self,
        account_hash: str,
        period_from: str,
        period_to: str,
        currency: str,
        row_fingerprints: list[str],
    ) -> bool:
        rows = self._execute(
            f"SELECT s.statement_id, t.row_fingerprint FROM statement s "
            f"LEFT JOIN statement_transaction t ON t.statement_id=s.statement_id "
            f"WHERE s.account_hash={self.ph} AND s.period_from={self.ph} AND s.period_to={self.ph} "
            f"AND s.currency_code={self.ph} ORDER BY s.statement_id",
            (account_hash, period_from, period_to, currency),
        )
        existing: dict[str, list[str]] = {}
        for statement_id, fingerprint in rows:
            existing.setdefault(statement_id, [])
            if fingerprint is not None:
                existing[statement_id].append(fingerprint)
        expected = sorted(row_fingerprints)
        return any(sorted(fingerprints) == expected for fingerprints in existing.values())

    def transaction_keys(
        self, account_hash: str, period_from: str, period_to: str, currency: str
    ) -> list[tuple]:
        """Return transaction fields used for row-level duplicate matching."""
        return self._execute(
            f"SELECT t.movement_date, t.value_date, t.description, t.amount_minor, t.source "
            f"FROM statement s JOIN statement_transaction t ON t.statement_id=s.statement_id "
            f"WHERE s.account_hash={self.ph} AND s.period_from={self.ph} AND s.period_to={self.ph} "
            f"AND s.currency_code={self.ph}",
            (account_hash, period_from, period_to, currency),
        )

    def upsert_heading_map(self, profile_id: str, columns: dict) -> None:
        for ordinal, (canon, heading) in enumerate(columns.items(), start=1):
            self._execute(
                self._ignore_insert(
                    "source_heading_map",
                    ("profile_id", "canonical_field", "source_heading", "ordinal"),
                ),
                (profile_id, canon, heading, ordinal),
            )

    @abstractmethod
    def _ignore_insert(self, table: str, cols: tuple) -> str: ...

    def insert_statement(self, data: dict) -> None:
        self._insert("statement", STATEMENT_COLS, data)

    def insert_transaction(self, data: dict) -> int:
        safe_cols = validate_sql_identifiers(TXN_COLS)
        marks = ",".join([self.ph] * len(safe_cols))
        return self._insert_id(
            f"INSERT INTO statement_transaction ({','.join(safe_cols)}) VALUES ({marks})",
            tuple(data.get(c) for c in safe_cols),
            "transaction_id",
        )

    def insert_finding(self, data: dict) -> None:
        self._insert("pii_finding", FINDING_COLS, data)

    # -- audit -----------------------------------------------------------------------------
    def audit_tail(self) -> tuple[int, str]:
        rows = self._execute("SELECT seq, event_hash FROM audit_event ORDER BY seq DESC LIMIT 1")
        return (rows[0][0], rows[0][1]) if rows else (0, "0" * 64)

    def audit_insert(self, data: dict) -> None:
        self._insert("audit_event", AUDIT_COLS, data)

    def audit_rows(self) -> list[tuple]:
        return self._execute(
            "SELECT seq, event_ts, run_id, actor, event_type, detail_json, prev_hash, event_hash "
            "FROM audit_event ORDER BY seq"
        )
