import contextlib
import dataclasses
import io
import unittest
from unittest import mock

from helpers import Env

from bse import cli
from bse.bank import source_hash
from bse.persistence import open_repository
from bse.privacy.hasher import PiiHasher


class DefaultSourceTests(unittest.TestCase):
    """Transactions loaded without a source get the only configured bank, stored as a keyed hash."""

    def setUp(self):
        self.env = Env()
        self.addCleanup(self.env.cleanup)
        self.env.migrate()
        self.repo = open_repository(self.env.settings().database)
        self.addCleanup(self.repo.close)
        self.repo._execute("PRAGMA foreign_keys = OFF")
        for number, source in ((1, None), (2, "kept")):
            self.repo._execute(
                "INSERT INTO statement_transaction (statement_id,row_no,movement_date,value_date,description,"
                "amount_minor,ledger_balance_minor,row_fingerprint,source) VALUES ('s',?,'2026-01-01',"
                "'2026-01-01','x',-1,0,?,?)",
                (number, str(number), source),
            )

    def apply(self, *banks):
        settings = dataclasses.replace(self.env.settings(), banks=banks)
        keys = mock.patch.object(cli, "load_keys", return_value=cli.load_keys(self.env.environ))
        with keys, contextlib.redirect_stdout(io.StringIO()) as out:
            cli._apply_default_source(settings)
        return out.getvalue()

    def sources(self):
        return [
            r[0]
            for r in self.repo._execute("SELECT source FROM statement_transaction ORDER BY row_no")
        ]

    # The single configured name fills empty rows only, as a hash, after a backup.
    def test_single_bank_fills_empty_rows_with_a_hash(self):
        output = self.apply("Example Bank")
        keys = cli.load_keys(self.env.environ)
        expected = source_hash(PiiHasher(keys.hmac_key, keys.hmac_key_id), "Example Bank")
        self.assertEqual([expected, "kept"], self.sources())
        self.assertNotIn("Example", expected)
        self.assertIn("database backup:", output)

    # With no bank or several banks nothing is guessed.
    def test_no_guess_without_exactly_one_bank(self):
        for banks in ((), ("A", "B")):
            self.assertIn("have no source", self.apply(*banks))
            self.assertEqual([None, "kept"], self.sources())


if __name__ == "__main__":
    unittest.main()
