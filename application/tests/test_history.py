import contextlib
import io
import unittest
from datetime import datetime, timezone
from unittest import mock

import openpyxl
from helpers import Env

from bse import cli, history
from bse.persistence import open_repository
from bse.report_workbook import create_report


class HistoryTests(unittest.TestCase):
    """A budget of 100 from the start, raised to 300 on 1 December; one 10.00 purchase in each month."""

    def setUp(self):
        self.env = Env()
        self.addCleanup(self.env.cleanup)
        self.env.migrate()
        self.repo = open_repository(self.env.settings().database)
        self.addCleanup(self.repo.close)
        run = self.repo._execute
        run("PRAGMA foreign_keys = OFF")
        run("INSERT INTO category (name,name_key) VALUES ('Grocery','grocery')")
        run(
            "INSERT INTO budget_item (description,major_category,minor_category,payment_frequency,"
            "amount_per_frequency_minor,currency_code) VALUES ('Food','Grocery','Grocery','Monthly',10000,'EUR')"
        )
        run(
            "INSERT INTO budget_income (description,amount_minor,currency_code) VALUES ('Salary',90000,'USD')"
        )
        run("INSERT INTO vendor_rule (line_no,pattern,category) VALUES (0,'SHOP','Grocery')")
        for number, day in enumerate(("2026-11-10", "2026-12-10"), start=1):
            run(
                "INSERT INTO statement_transaction (statement_id,row_no,movement_date,value_date,description,"
                "amount_minor,ledger_balance_minor,row_fingerprint) VALUES ('s',?,?,?,'SHOP',-1000,0,?)",
                (number, day, day, str(number)),
            )
        self.first = history.record(
            self.repo, "baseline", datetime(2026, 11, 1, tzinfo=timezone.utc)
        )

    def amount(self, minor, when):
        self.repo._execute("UPDATE budget_item SET amount_per_frequency_minor=?", (minor,))
        return history.record(
            self.repo, "change", datetime(2026, 12, when, 12, tzinfo=timezone.utc)
        )

    def report(self, date_from, date_to, **kwargs):
        template = self.env.tmp / "template.xlsx"
        wb = openpyxl.Workbook()
        wb.active.title = "Rolling Income Expenditure"
        wb.save(template)
        path = create_report(
            self.env.db,
            template,
            self.env.tmp / f"{date_to}{len(kwargs)}.xlsx",
            date_from,
            date_to,
            **kwargs,
        )
        return openpyxl.load_workbook(path)

    def total_budget_left(self, book):
        ws = book["Rolling Income Expenditure"]
        row = next(r for r in range(1, ws.max_row + 1) if ws.cell(r, 1).value == "Total till date")
        return ws.cell(row, 3).value

    # A version holds only what changed; nothing is recorded when nothing changed.
    def test_only_changes_are_stored(self):
        second = self.amount(30000, 1)
        self.assertIsNone(history.record(self.repo, "again"))
        (change,) = history.changes_of(self.repo, second)
        self.assertEqual(
            ("update", "100.00 EUR Monthly", "300.00 EUR Monthly"),
            (change["operation"], *history.describe(change)[1:]),
        )

    # Returning to an earlier amount is a new version with its own identifier.
    def test_reverting_creates_a_new_version(self):
        ids = [self.first, self.amount(30000, 1), self.amount(10000, 2)]
        self.assertEqual(3, len(set(ids)))
        self.assertEqual(history.state_at(self.repo, 1), history.state_at(self.repo, 3))

    # Each month uses the version then in effect; the year-to-date adds those monthly budgets.
    def test_report_uses_the_budget_in_effect(self):
        second = self.amount(30000, 1)
        self.assertEqual(90.0, self.total_budget_left(self.report("2026-11-01", "2026-11-30")))
        both = self.report("2026-11-01", "2026-12-31")
        self.assertEqual(380.0, self.total_budget_left(both))  # 100 + 300 - 20
        rows = list(both["Budget History"].iter_rows(values_only=True))
        months = {r[0]: r for r in rows if str(r[0]).startswith("2026-")}
        self.assertEqual((self.first, 100), (months["2026-11"][1], months["2026-11"][3]))
        self.assertEqual(
            (second, 300, "900.00 USD"),
            (months["2026-12"][1], months["2026-12"][3], months["2026-12"][6]),
        )

    # A past report can still be asked to use today's budget.
    def test_current_budget_can_be_chosen(self):
        self.amount(30000, 1)
        self.assertEqual(
            290.0,
            self.total_budget_left(self.report("2026-11-01", "2026-11-30", current_budget=True)),
        )

    # A deleted category still appears in reports for the period in which it existed.
    def test_deleted_entries_are_reconstructed(self):
        self.repo._execute("INSERT INTO category (name,name_key) VALUES ('Travel','travel')")
        history.record(self.repo, "add", datetime(2026, 12, 1, 12, tzinfo=timezone.utc))
        self.repo._execute("DELETE FROM category WHERE name_key='travel'")
        history.record(self.repo, "delete", datetime(2026, 12, 20, 12, tzinfo=timezone.utc))
        headings = [
            c.value
            for row in self.report("2026-11-01", "2026-12-05").worksheets[0].iter_rows(max_row=6)
            for c in row
        ]
        self.assertIn("Travel", headings)

    # An effective date can be corrected, except on the first version.
    def test_effective_date_correction(self):
        second = self.amount(30000, 20)
        history.set_effective(self.repo, second, "2026-11-01")
        self.assertEqual(second, history.version_at(self.repo, "2026-11-30")["version_id"])
        with self.assertRaises(history.BseError):
            history.set_effective(self.repo, self.first, "2026-11-01")

    # A budget command records a version by itself, and history can be listed.
    def test_commands_record_versions(self):
        out = io.StringIO()
        with (
            mock.patch.object(cli, "_load", return_value=self.env.settings()),
            contextlib.redirect_stdout(out),
        ):
            self.assertEqual(0, cli.main(["category", "add", "Travel"]))
            self.assertEqual(0, cli.main(["budget", "version", "list"]))
        self.assertIn("budget version: V", out.getvalue())
        self.assertEqual(2, len(history.versions(self.repo)))


if __name__ == "__main__":
    unittest.main()
