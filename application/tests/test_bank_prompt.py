import contextlib
import io
import unittest
from types import SimpleNamespace
from unittest import mock

from helpers import Env

from bse import cli, watcher
from bse.bank import ask_bank
from bse.errors import BseError

BANKS = ("Alpha Bank", "Beta Bank")


def answers(*values):
    remaining = iter(values)
    return lambda prompt: next(remaining)


class AskBankTests(unittest.TestCase):
    def ask(self, banks, *values):
        with contextlib.redirect_stdout(io.StringIO()):
            return ask_bank(banks, "s.xlsx", answers(*values))

    # A matching answer returns the configured spelling, after a wrong one is refused.
    def test_answer_must_match_a_configured_bank(self):
        self.assertEqual("Beta Bank", self.ask(BANKS, "Gamma", "  beta bank "))

    # Three wrong answers reject the statement; a blank answer is only accepted with one bank.
    def test_rejected_after_three_attempts_and_blank_means_the_only_bank(self):
        with self.assertRaises(BseError):
            self.ask(BANKS, "x", "", "y")
        self.assertEqual("Alpha Bank", self.ask(("Alpha Bank",), ""))

    # Closed input means nobody to ask, so the caller falls back to its default.
    def test_no_one_to_ask(self):
        def closed(prompt):
            raise EOFError
        self.assertIsNone(ask_bank(BANKS, "s.xlsx", closed))

    # The command asks in a terminal, and does not ask when the bank was given.
    def test_extract_command_prompts_only_when_needed(self):
        settings = SimpleNamespace(banks=BANKS)
        result = SimpleNamespace(summary=lambda: "ok", exit_code=0)
        for given, expected_calls in ((None, 1), ("Alpha Bank", 0)):
            args = SimpleNamespace(file="s.xlsx", dry_run=False, bank=given)
            with mock.patch.object(cli, "_load", return_value=settings), \
                    mock.patch.object(cli, "build_context"), \
                    mock.patch.object(cli, "_interactive", return_value=True), \
                    mock.patch.object(cli, "ask_bank", return_value="Beta Bank") as ask, \
                    mock.patch.object(cli, "run_extract", return_value=result) as run, \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(0, cli.cmd_extract(args))
            self.assertEqual(expected_calls, ask.call_count)
            self.assertEqual(given or "Beta Bank", run.call_args.kwargs["bank"])


class WatcherPromptTests(unittest.TestCase):
    def setUp(self):
        self.env = Env()
        self.addCleanup(self.env.cleanup)
        self.env.migrate()
        self.env.workbook()
        self.settings = self.env.settings()

    def watch(self, ask):
        class Stop(Exception):
            pass
        polls = mock.patch.object(watcher.time, "sleep", side_effect=[None, None, None, Stop()])
        with polls, contextlib.redirect_stdout(io.StringIO()) as out, self.assertRaises(Stop):
            watcher.watch_inbox(self.settings, self.env.context(self.settings), environ=self.env.environ,
                                poll_seconds=1, ask=ask)
        return out.getvalue()

    # The watcher asks once per statement and loads it with the matching bank.
    def test_statement_is_loaded_after_the_answer(self):
        ask = mock.Mock(return_value=self.settings.banks[0])
        self.assertIn("COMPLETED", self.watch(ask))
        self.assertEqual(1, ask.call_count)

    # A statement with no matching name stays in the inbox, unread, and is not asked about again.
    def test_unmatched_name_leaves_the_file(self):
        ask = mock.Mock(return_value="Somebody Else")
        self.assertIn("left in the inbox", self.watch(ask))
        self.assertEqual(3, ask.call_count)
        self.assertEqual(1, len(list(self.env.inbox.glob("*.xlsx"))))
        self.assertEqual([(0,)], self.env.sql("SELECT COUNT(*) FROM statement_transaction"))


if __name__ == "__main__":
    unittest.main()
