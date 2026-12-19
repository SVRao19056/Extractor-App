import os
import sys
import unittest
import types
import sqlite3
import tempfile
from pathlib import Path
from unittest.mock import patch
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from bse.errors import BseError
from bse.persistence.postgres import PostgresRepository


class PersonalBudgetSchemaTests(unittest.TestCase):
    def test_budget_migration_creates_categories_and_crud_tables(self):
        project = Path(__file__).resolve().parents[2]
        connection = sqlite3.connect(":memory:")
        connection.execute("PRAGMA foreign_keys = ON")
        for migration in sorted((project / "database" / "migrations" / "sqlite").glob("*.sql")):
            connection.executescript(migration.read_text(encoding="utf-8"))

        tables = {row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertIn("budget_category", tables)
        self.assertIn("budget_item", tables)
        self.assertIn("budget_income", tables)
        self.assertEqual(24, connection.execute("SELECT count(*) FROM budget_category").fetchone()[0])

        connection.execute(
            "INSERT INTO budget_item "
            "(description,major_category,minor_category,payment_frequency,amount_per_frequency_minor,currency_code) "
            "VALUES (?,?,?,?,?,?)",
            ("Groceries", "Grocery", "Grocery", "Monthly", 20000, "EUR"))
        connection.execute(
            "INSERT INTO budget_income (description,amount_minor,currency_code) VALUES (?,?,?)",
            ("Main income", 181000, "EUR"))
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
    def test_connect_execute_insert_and_lifecycle(self):
        connection = FakeConnection()
        psycopg = types.SimpleNamespace(connect=lambda **_kwargs: connection)
        repo = PostgresRepository({"host": "localhost", "dbname": "bse", "user": "bse"})
        with patch.dict(sys.modules, {"psycopg": psycopg}):
            repo.connect()

        self.assertIs(repo._conn, connection)
        self.assertEqual(repo._execute("SELECT value"), [("ok",)])
        self.assertEqual(repo.insert_transaction({
            "statement_id": "statement", "row_no": 1, "movement_date": "2026-11-15",
            "value_date": "2026-11-15", "description": "test", "amount_minor": -100,
            "ledger_balance_minor": 100, "pii_flag": False, "row_fingerprint": "fingerprint",
        }), 123)
        repo.begin()
        repo.commit()
        repo.rollback()
        repo._script("CREATE TABLE test (id integer)")
        repo.close()
        self.assertTrue(connection.closed)
        self.assertIsNone(repo._conn)

    def test_connect_and_write_errors_are_mapped(self):
        psycopg = types.SimpleNamespace(connect=lambda **_kwargs: (_ for _ in ()).throw(RuntimeError("denied")))
        repo = PostgresRepository({"host": "localhost", "dbname": "bse", "user": "bse"})
        with patch.dict(sys.modules, {"psycopg": psycopg}):
            with self.assertRaises(BseError) as raised:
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

    def test_adapt_and_insert_ignore_helpers(self):
        repo = PostgresRepository({}, {})
        self.assertEqual(repo._adapt(("2026-11-15", "unchanged")), (date(2026, 11, 15), "unchanged"))
        self.assertIn("ON CONFLICT DO NOTHING", repo._ignore_insert("table", ("id",)))


if __name__ == "__main__":
    unittest.main()
