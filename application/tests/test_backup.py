import contextlib
import io
import os
import sqlite3
import unittest
from unittest import mock

from helpers import Env

from bse import cli
from bse.backup import backup_database
from bse.errors import BseError


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.env = Env()
        self.addCleanup(self.env.cleanup)
        self.env.migrate()
        self.database = self.env.settings().database
        self.folder = self.env.db.parent / "backups"

    # Verifies the SQLite backup snapshot preserves data as it existed before subsequent changes (mode 0600 on POSIX).
    def test_copy_holds_the_data_as_it_was(self):
        with contextlib.closing(sqlite3.connect(self.env.db)) as con, con:
            con.execute("INSERT INTO share_exclusion (category) VALUES ('before')")
        copy = backup_database(self.database, "test")
        with contextlib.closing(sqlite3.connect(self.env.db)) as con, con:
            con.execute("DELETE FROM share_exclusion")
        with contextlib.closing(sqlite3.connect(copy)) as con:
            self.assertEqual([("before",)], con.execute("SELECT category FROM share_exclusion").fetchall())
        if os.name != "nt":
            self.assertEqual(0o600, copy.stat().st_mode & 0o777)

    # Verifies backup_database returns None when the configured SQLite file does not exist yet.
    def test_nothing_to_copy(self):
        self.assertIsNone(backup_database({"driver": "sqlite", "path": str(self.env.tmp / "none.db")}, "x"))

    # Verifies backup_database warns and returns None for non-SQLite database drivers.
    def test_non_sqlite_warns_and_returns_none(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertIsNone(backup_database({"driver": "postgres", "host": "localhost"}, "x"))
        self.assertIn("automatic backup covers SQLite only", buf.getvalue())

    # Verifies a corrupt SQLite file raises BseError and leaves no partial backup file behind.
    def test_failed_copy_raises_and_leaves_no_file(self):
        broken = self.env.tmp / "broken.sqlite3"
        broken.write_bytes(b"not a database" * 100)
        with self.assertRaises(BseError):
            backup_database({"driver": "sqlite", "path": str(broken)}, "x")
        self.assertEqual([], list(self.folder.glob("broken-*")))

    def run_cli(self, *argv):
        with mock.patch.object(cli, "_load", return_value=self.env.settings()), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return cli.main(list(argv))

    # Verifies CLI listing skips backup while db backup and data-changing commands create labelled backups.
    def test_changing_commands_back_up_and_listing_does_not(self):
        self.run_cli("rule", "list")
        self.assertEqual([], list(self.folder.glob("*")))
        self.run_cli("db", "backup")
        self.assertEqual(1, len(list(self.folder.glob("*-manual.sqlite3"))))
        with mock.patch.object(cli, "cmd_rule", return_value=0) as command:
            self.run_cli("rule", "delete", "x")
        command.assert_called_once()
        self.assertEqual(1, len(list(self.folder.glob("*-rule-delete.sqlite3"))))

    # Verifies a CLI command is aborted and never executed when its automatic backup fails.
    def test_command_does_not_run_when_the_backup_fails(self):
        with mock.patch.object(cli, "backup_database", side_effect=BseError("E-FILE-ACCESS", "failed")), \
                mock.patch.object(cli, "cmd_db_migrate", return_value=0) as command:
            self.assertNotEqual(0, self.run_cli("db", "migrate"))
        command.assert_not_called()


if __name__ == "__main__":
    unittest.main()
