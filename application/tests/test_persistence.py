import os
import sqlite3
import sys
import tempfile
import types
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from bse.persistence import open_repository
from bse.persistence.sqlite import SqliteRepository

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from bse.errors import BseError
from bse.persistence.postgres import PostgresRepository


class PersonalBudgetSchemaTests(unittest.TestCase):
    # Verifies SQLite migrations create seeded budget_category, budget_item and budget_income tables.
    def test_budget_migration_creates_categories_and_crud_tables(self):
        project = Path(__file__).resolve().parents[2]
        connection = sqlite3.connect(":memory:")
        connection.execute("PRAGMA foreign_keys = ON")
        for migration in sorted((project / "database" / "migrations" / "sqlite").glob("*.sql")):
            connection.executescript(migration.read_text(encoding="utf-8"))

        tables = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        self.assertIn("budget_category", tables)
        self.assertIn("budget_item", tables)
        self.assertIn("budget_income", tables)
        self.assertEqual(
            24, connection.execute("SELECT count(*) FROM budget_category").fetchone()[0]
        )

        connection.execute(
            "INSERT INTO budget_item "
            "(description,major_category,minor_category,payment_frequency,amount_per_frequency_minor,currency_code) "
            "VALUES (?,?,?,?,?,?)",
            ("Groceries", "Grocery", "Grocery", "Monthly", 20000, "EUR"),
        )
        connection.execute(
            "INSERT INTO budget_income (description,amount_minor,currency_code) VALUES (?,?,?)",
            ("Main income", 181000, "EUR"),
        )
        self.assertEqual(1, connection.execute("SELECT count(*) FROM budget_item").fetchone()[0])
        self.assertEqual(1, connection.execute("SELECT count(*) FROM budget_income").fetchone()[0])
        connection.close()


class RecordingRepository(PostgresRepository):
    def __init__(self):
        super().__init__({}, {})
        self.calls = []

    def _execute(self, sql, params=()):
        self.calls.append((sql, params))
        return []


class PostgresLookupTests(unittest.TestCase):
    # Verifies PostgresRepository.transaction_keys scopes queries by account, period and currency.
    def test_transaction_keys_uses_account_period_currency_scope(self):
        repo = RecordingRepository()

        repo.transaction_keys("account-hash", "2026-11-15", "2026-11-24", "EUR")

        sql, params = repo.calls[-1]
        self.assertIn("FROM statement s JOIN statement_transaction", sql)
        self.assertIn("s.account_hash=%s", sql)
        self.assertIn("s.period_from=%s", sql)
        self.assertIn("s.period_to=%s", sql)
        self.assertIn("s.currency_code=%s", sql)
        self.assertEqual(params, ("account-hash", date(2026, 11, 15), date(2026, 11, 24), "EUR"))

    # Verifies PostgresRepository.transaction_keys converts ISO period boundary strings to date objects.
    def test_postgres_transaction_keys_convert_statement_boundaries_to_dates(self):
        repo = RecordingRepository()

        repo.transaction_keys("account-hash", "2026-11-15", "2026-11-24", "EUR")

        _, params = repo.calls[-1]
        self.assertIsInstance(params[1], date)
        self.assertIsInstance(params[2], date)


class FakeCursor:
    def __init__(self, rows=None, description=None):
        self.rows = rows or []
        self.description = description

    def fetchall(self):
        return self.rows


class FakeConnection:
    def __init__(self):
        self.closed = False
        self.calls = []

    def execute(self, sql, params=()):
        self.calls.append((sql, params))
        if "RETURNING transaction_id" in sql:
            return FakeCursor([(123,)], [("transaction_id",)])
        if sql == "SELECT value":
            return FakeCursor([("ok",)], [("value",)])
        if sql == "FAIL":
            raise RuntimeError("failure")
        return FakeCursor()

    def close(self):
        self.closed = True


class PostgresRepositoryTests(unittest.TestCase):
    # Verifies PostgresRepository connect, execute, insert_transaction, transaction controls, _script and close.
    def test_connect_execute_insert_and_lifecycle(self):
        connection = FakeConnection()
        psycopg = types.SimpleNamespace(connect=lambda **_kwargs: connection)
        repo = PostgresRepository({"host": "localhost", "dbname": "bse", "user": "bse"})
        with patch.dict(sys.modules, {"psycopg": psycopg}):
            repo.connect()

        self.assertIs(repo._conn, connection)
        self.assertEqual(repo._execute("SELECT value"), [("ok",)])
        self.assertEqual(
            repo.insert_transaction(
                {
                    "statement_id": "statement",
                    "row_no": 1,
                    "movement_date": "2026-11-15",
                    "value_date": "2026-11-15",
                    "description": "test",
                    "amount_minor": -100,
                    "ledger_balance_minor": 100,
                    "pii_flag": False,
                    "row_fingerprint": "fingerprint",
                }
            ),
            123,
        )
        repo.begin()
        repo.commit()
        repo.rollback()
        repo._script("CREATE TABLE test (id integer)")
        repo.close()
        self.assertTrue(connection.closed)
        self.assertIsNone(repo._conn)

    # Verifies PostgresRepository maps connection, query and script failures to typed BseError codes.
    def test_connect_and_write_errors_are_mapped(self):
        psycopg = types.SimpleNamespace(
            connect=lambda **_kwargs: (_ for _ in ()).throw(RuntimeError("denied"))
        )
        repo = PostgresRepository({"host": "localhost", "dbname": "bse", "user": "bse"})
        with (
            patch.dict(sys.modules, {"psycopg": psycopg}),
            self.assertRaises(BseError) as raised,
        ):
            repo.connect()
        self.assertEqual(raised.exception.code, "E-DB-CONNECT")

        repo._conn = FakeConnection()
        with self.assertRaises(BseError) as raised:
            repo._execute("FAIL")
        self.assertEqual(raised.exception.code, "E-DB-WRITE")

        repo._conn = FakeConnection()
        repo._conn.execute = lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("schema"))
        with self.assertRaises(BseError) as raised:
            repo._script("FAIL")
        self.assertEqual(raised.exception.code, "E-DB-SCHEMA")

    # Verifies PostgresRepository._adapt parses ISO date strings and _ignore_insert uses ON CONFLICT DO NOTHING.
    def test_adapt_and_insert_ignore_helpers(self):
        repo = PostgresRepository({}, {})
        self.assertEqual(
            repo._adapt(("2026-11-15", "unchanged")), (date(2026, 11, 15), "unchanged")
        )
        self.assertIn("ON CONFLICT DO NOTHING", repo._ignore_insert("table", ("id",)))


class SqliteAndBaseRepositoryTests(unittest.TestCase):
    # Verifies open_repository dispatches to PostgresRepository and rejects unsupported database drivers.
    def test_open_repository_postgres_and_unknown_driver(self):
        connection = FakeConnection()
        psycopg = types.SimpleNamespace(connect=lambda **_kwargs: connection)
        with patch.dict(sys.modules, {"psycopg": psycopg}):
            repo = open_repository(
                {"driver": "postgres", "host": "localhost", "dbname": "bse", "user": "bse"}
            )
        self.assertIsInstance(repo, PostgresRepository)
        repo.close()

        with self.assertRaises(BseError) as raised:
            open_repository({"driver": "oracle"})
        self.assertEqual(raised.exception.code, "E-CFG-MISSING")

    # Verifies SqliteRepository maps connect, constraint, insert_id and script failures and ignores idle rollback errors.
    def test_sqlite_error_mapping_and_rollback(self):
        with tempfile.TemporaryDirectory() as td:
            blocker = Path(td) / "not-a-dir"
            blocker.write_text("x", encoding="utf-8")
            bad = SqliteRepository(str(blocker / "db.sqlite3"))
            with self.assertRaises(BseError) as raised:
                bad.connect()
            self.assertEqual(raised.exception.code, "E-DB-CONNECT")

            repo = SqliteRepository(str(Path(td) / "ok.sqlite3"))
            repo.connect()
            try:
                repo._script("CREATE TABLE t (id INTEGER PRIMARY KEY, code TEXT UNIQUE)")
                repo._execute("INSERT INTO t (code) VALUES ('a')")
                with self.assertRaises(BseError) as raised:
                    repo._execute("INSERT INTO t (code) VALUES ('a')")
                self.assertEqual(raised.exception.code, "E-DB-WRITE")
                self.assertEqual(raised.exception.detail, "constraint violation")

                with self.assertRaises(BseError) as raised:
                    repo._insert_id("INSERT INTO missing (x) VALUES (?)", (1,), "id")
                self.assertEqual(raised.exception.code, "E-DB-WRITE")

                with self.assertRaises(BseError) as raised:
                    repo._script("INVALID SQL STATEMENT")
                self.assertEqual(raised.exception.code, "E-DB-SCHEMA")

                repo.rollback()  # no active transaction: sqlite3.Error is swallowed
            finally:
                repo.close()

    # Verifies missing migrations folders and checksum-modified applied migrations raise E-DB-SCHEMA.
    def test_migrations_dir_missing_and_modified_migration_detected(self):
        with tempfile.TemporaryDirectory() as td:
            mig_dir = Path(td) / "migrations"
            (mig_dir / "sqlite").mkdir(parents=True)
            sql_file = mig_dir / "sqlite" / "0001_test.sql"
            sql_file.write_text("CREATE TABLE sample (id INTEGER PRIMARY KEY);", encoding="utf-8")
            repo = SqliteRepository(str(Path(td) / "db.sqlite3"))
            repo.connect()
            try:
                with patch.dict(os.environ, {"BSE_MIGRATIONS_DIR": str(Path(td) / "missing")}):
                    with self.assertRaises(BseError) as raised:
                        repo.migrate()
                    self.assertEqual(raised.exception.code, "E-DB-SCHEMA")

                with patch.dict(os.environ, {"BSE_MIGRATIONS_DIR": str(mig_dir)}):
                    self.assertEqual(repo.migrate(), ["0001_test"])
                    sql_file.write_text(
                        "CREATE TABLE sample (id INTEGER PRIMARY KEY, x TEXT);", encoding="utf-8"
                    )
                    with self.assertRaises(BseError) as raised:
                        repo.migrate()
                    self.assertEqual(raised.exception.code, "E-DB-SCHEMA")
                    with self.assertRaises(BseError) as raised:
                        repo.check_schema()
                    self.assertEqual(raised.exception.code, "E-DB-SCHEMA")
            finally:
                repo.close()

    # Verifies update_run ignores non-updatable columns and statement_data_exists matches fingerprint sets accurately.
    def test_update_run_empty_and_statement_data_exists(self):
        with tempfile.TemporaryDirectory() as td:
            repo = SqliteRepository(str(Path(td) / "db.sqlite3"))
            repo.connect()
            try:
                repo.migrate()
                repo.update_run("nonexistent", unknown_col="ignored")  # no updatable columns: no-op
                self.assertFalse(
                    repo.statement_data_exists("acc", "2026-11-01", "2026-11-30", "EUR", ["fp1"])
                )
                repo.insert_run(
                    {
                        "run_id": "r1",
                        "started_at": "2026-11-01T00:00:00Z",
                        "environment": "dev",
                        "app_version": "0.1.0",
                        "profile_id": "p",
                        "profile_version": "1",
                        "region_code": "PT",
                        "currency_code": "EUR",
                        "settings_digest": "d",
                        "hmac_key_id": "k1",
                        "input_file_sha256": "s",
                        "input_file_name": "f",
                        "status": "COMPLETED",
                    }
                )
                repo.insert_statement(
                    {
                        "statement_id": "s1",
                        "run_id": "r1",
                        "region_code": "PT",
                        "currency_code": "EUR",
                        "account_hash": "acc",
                        "holder_hash": "hol",
                        "hmac_key_id": "k1",
                        "period_from": "2026-11-01",
                        "period_to": "2026-11-30",
                    }
                )
                repo.insert_transaction(
                    {
                        "statement_id": "s1",
                        "row_no": 1,
                        "movement_date": "2026-11-02",
                        "value_date": "2026-11-02",
                        "description": "desc",
                        "amount_minor": -100,
                        "ledger_balance_minor": 900,
                        "pii_flag": 0,
                        "row_fingerprint": "fp1",
                        "source": "src",
                    }
                )
                self.assertTrue(
                    repo.statement_data_exists("acc", "2026-11-01", "2026-11-30", "EUR", ["fp1"])
                )
                self.assertFalse(
                    repo.statement_data_exists("acc", "2026-11-01", "2026-11-30", "EUR", ["fp2"])
                )
            finally:
                repo.close()


if __name__ == "__main__":
    unittest.main()
