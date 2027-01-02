import contextlib
import io
import unittest
from unittest import mock

from helpers import Env

from bse import watcher
from bse.bank import folder_names, verify_account
from bse.errors import BseError
from bse.persistence import open_repository
from bse.pipeline import run_extract

HASH_HEX_LENGTH = 64  # Test assertion for SHA-256 hexadecimal output length.


class BankSecurityTests(unittest.TestCase):
    """Strict settings: a statement loads only when its account is registered to the bank it is filed under."""

    def setUp(self):
        self.env = Env()
        self.addCleanup(self.env.cleanup)
        self.env.migrate()
        self.env.workbook()
        self.settings = self.env.settings()
        self.settings.security.update(require_enrolled_account=True, max_statements_per_hour=30)
        self.context = self.env.context(self.settings)

    def extract(self, name="statement.xlsx", **kwargs):
        return run_extract(
            self.settings,
            self.context,
            name,
            environ=self.env.environ,
            defer_file_routing=True,
            **kwargs,
        )

    def count(self):
        return self.env.sql("SELECT COUNT(*) FROM statement_transaction")[0][0]

    # An unregistered account is rejected before anything is stored; after registering, it loads.
    def test_account_must_be_registered(self):
        self.assertEqual("E-BANK-UNKNOWN", self.extract().code)
        self.assertEqual(0, self.count())
        self.assertEqual("DRY_RUN", self.extract(enrol_account=True).status)
        self.assertEqual(0, self.count())
        self.assertEqual("COMPLETED", self.extract().status)
        ((source, account, holder),) = self.env.sql(
            "SELECT source,account_hash,holder_hash FROM bank_account"
        )
        self.assertTrue(all(len(v) == HASH_HEX_LENGTH for v in (source, account, holder)))

    # The same account filed under another bank, or with another holder, is rejected.
    def test_wrong_bank_and_wrong_holder_are_rejected(self):
        repo = open_repository(self.settings.database)
        self.addCleanup(repo.close)
        repo._execute("INSERT INTO bank_account VALUES ('bank-a','acc','holder','2026-01-01')")
        verify_account(repo, "bank-a", "acc", "holder", single_bank=False, required=True)
        for source, holder in (("bank-b", "holder"), ("bank-a", "someone")):
            with self.assertRaises(BseError) as caught:
                verify_account(repo, source, "acc", holder, single_bank=False, required=False)
            self.assertEqual("E-BANK-MISMATCH", caught.exception.code)

    # An account with loaded history needs no registration.
    def test_loaded_history_is_trusted(self):
        self.extract(enrol_account=True)
        self.extract()
        repo = open_repository(self.settings.database)
        self.addCleanup(repo.close)
        repo._execute("DELETE FROM bank_account")
        self.assertEqual("DUPLICATE", self.extract().status)

    # Bank names that would escape or collide with inbox folders are refused.
    def test_unsafe_folder_names(self):
        for name in ("../x", "a/b", "Unmatched Items", "trailing.", ".."):
            with self.assertRaises(BseError):
                folder_names((name,))
        self.assertEqual(("My Bank",), folder_names(("My Bank",)))

    def watch(self):
        class Stop(Exception):
            pass

        polls = mock.patch.object(watcher.time, "sleep", side_effect=[None, None, None, Stop()])
        with polls, contextlib.redirect_stdout(io.StringIO()) as out, self.assertRaises(Stop):
            watcher.watch_inbox(
                self.settings, self.context, environ=self.env.environ, poll_seconds=1
            )
        return out.getvalue()

    # A statement in a bank's folder is loaded as that bank's.
    def test_watcher_takes_the_bank_from_the_folder(self):
        folder = self.env.inbox / self.settings.banks[0]
        folder.mkdir()
        (self.env.inbox / "statement.xlsx").rename(folder / "statement.xlsx")
        self.extract(f"{folder.name}/statement.xlsx", enrol_account=True)
        self.assertIn("COMPLETED", self.watch())
        self.assertEqual(10, self.count())

    # Beyond the hourly limit files wait, unread, and no backup is made for them.
    def test_hourly_limit_leaves_files_waiting(self):
        self.extract()  # one rejected run counts towards the limit
        self.settings.security["max_statements_per_hour"] = 1
        self.assertIn("hourly limit reached", self.watch())
        self.assertTrue((self.env.inbox / "statement.xlsx").is_file())
        self.assertEqual([], list((self.env.db.parent / "backups").glob("*")))


if __name__ == "__main__":
    unittest.main()
