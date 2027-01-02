"""
File: test_identity_migrations.py
Module: integration_tests.test_identity_migrations
Purpose: Verify Stage 1 identity migrations create the required zero-PII tables.
Inputs: Ephemeral SQLite database and repository migration SQL.
Outputs: Real open, migrate, inspect, and close lifecycle assertions.
"""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path


class IdentityMigrationIntegrationTests(unittest.TestCase):
    """Purpose: Exercise the SQLite identity migration lifecycle against an ephemeral database."""

    # Verifies all Stage 1 identity tables are created, inspectable, and closed deterministically.
    def test_identity_migration_lifecycle(self) -> None:
        migration = (
            Path(__file__).resolve().parents[2]
            / "database"
            / "migrations"
            / "sqlite"
            / "0017_identity_stage1.sql"
        )
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "identity.sqlite3"
            with closing(sqlite3.connect(database)) as connection:
                connection.executescript(migration.read_text(encoding="utf-8"))
                tables = {
                    row[0]
                    for row in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type = 'table'"
                    )
                }
                connection.commit()
            self.assertTrue(
                {
                    "identity_user",
                    "identity_breadcrumb",
                    "identity_signin_history",
                    "identity_update_state",
                }.issubset(tables)
            )
