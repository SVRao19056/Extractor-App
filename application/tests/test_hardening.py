"""Edge cases and regressions for the statement loader, report and maintenance commands."""

import io
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

import openpyxl

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.dirname(__file__))

from helpers import Env
from test_budget import workbook as budget_workbook

from bse import budget, cli, mapping
from bse.errors import BseError
from bse.persistence import open_repository
from bse.pipeline import _error_name
from bse.report_workbook import create_report
from bse.watcher import watch_inbox

VODAFONE = "DD-VODAFONE PORTUGAL-COM. PESS"


class Base(unittest.TestCase):
    def setUp(self):
        self.env = Env()
        self.addCleanup(self.env.cleanup)
        self.env.migrate()
        self.repo = open_repository(self.env.settings().database)
        self.repo.connect()
        self.addCleanup(self.repo.close)

    def cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with (
            mock.patch.object(cli, "_load", return_value=self.env.settings()),
            mock.patch.dict(os.environ, self.env.environ),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            code = cli.main(list(argv))
        return code, out.getvalue() + err.getvalue()

    def statement(self, name="statement.xlsx", period="De 2026-06-01 a 2026-06-23", txns=None):
        path = self.env.workbook(name, txns=txns or [("2026-06-03", VODAFONE, -3500)])
        wb = openpyxl.load_workbook(path)
        wb.active["B4"] = period
        wb.save(path)
        return path

    def budget(self):
        budget.import_workbook(self.repo, budget_workbook(self.env.tmp / "budget.xlsx"), "EUR")
        mapping.set_rule(self.repo, "vodafone", "VODAFONE", "Power")

    def template(self):
        path = self.env.tmp / "template.xlsx"
        wb = openpyxl.Workbook()
        wb.active.title = "Rolling Income Expenditure"
        wb.create_sheet("Montepio statement")
        wb.save(path)
        return path

    def report(self, *dates, template=None, name="out.xlsx"):
        out = create_report(self.env.db, template or self.template(), self.env.tmp / name, *dates)
        return openpyxl.load_workbook(out)


class VodafoneRegressionTests(Base):
    # Verifies a June debit matched by a keyword rule rolls into Utility and appears on Original Transactions.
    def test_june_debit_reaches_utility_and_original_tab(self):
        self.budget()
        self.statement()
        self.assertEqual("COMPLETED", self.env.run("statement.xlsx").status)
        wb = self.report()
        rolling = wb["Rolling Income Expenditure"]
        column = next(c.column for c in rolling[3] if c.value == "Utility")
        self.assertEqual(35, rolling.cell(5, column).value)
        self.assertEqual(VODAFONE, wb["Original Transactions"]["C3"].value)


class ReportRangeTests(Base):
    def setUp(self):
        super().setUp()
        self.budget()
        self.statement()
        self.env.run("statement.xlsx")
        self.statement(
            "later.xlsx", "De 2026-07-01 a 2026-07-31", [("2026-07-05", "COMPRA LIDL", -1000)]
        )
        self.env.run("later.xlsx")

    def dates(self, wb):
        return [r[0] for r in wb["Original Transactions"].iter_rows(min_row=3, values_only=True)]

    # Verifies omitting report dates defaults to the latest imported statement period.
    def test_no_dates_selects_latest_statement(self):
        self.assertEqual(["2026-07-05"], self.dates(self.report()))

    # Verifies supplying only an end date selects transactions up to that date and updates the heading.
    def test_only_end_date_before_latest_statement(self):
        wb = self.report(None, "2026-06-30")
        self.assertEqual(["2026-06-03"], self.dates(wb))
        self.assertTrue(
            wb["Original Transactions"]["A1"].value.endswith("3 Jun 2026 to 30 Jun 2026")
        )

    # Verifies supplying only a start date after all loaded statements raises BseError.
    def test_only_start_date_after_latest_statement_is_rejected(self):
        with self.assertRaises(BseError):
            self.report("2026-09-01", None)

    # Verifies an explicit empty date range still generates a valid report with the requested heading.
    def test_entered_range_with_no_rows_still_produces_report(self):
        wb = self.report("2027-01-01", "2027-01-31")
        self.assertEqual([], self.dates(wb))
        self.assertIn("1 Jan 2027 to 31 Jan 2027", wb["Rolling Income Expenditure"]["A1"].value)

    # Verifies an explicit end date excludes later months from the Rolling Income Expenditure rows.
    def test_end_date_limits_rolling_months(self):
        labels = [
            c.value for c in self.report(None, "2026-06-30")["Rolling Income Expenditure"]["A"]
        ]
        self.assertIn("Current month (Jun)", labels)
        self.assertNotIn("Current month (Jul)", labels)

    # Verifies reusing a generated report as a template keeps one period heading and one Original Transactions tab.
    def test_report_reused_as_template_has_one_heading(self):
        self.report(name="first.xlsx")
        wb = self.report(template=self.env.tmp / "first.xlsx", name="second.xlsx")
        for ws in wb.worksheets:
            self.assertEqual(1, str(ws["A1"].value).count("Jul 2026 to"), ws.title)
        self.assertEqual(1, wb.sheetnames.count("Original Transactions"))

    # Verifies 'report generate' rejects a --from date that is after --to with exit code 2.
    def test_command_rejects_reversed_dates(self):
        code, output = self.cli(
            "report",
            "generate",
            "--template",
            str(self.template()),
            "--from",
            "2026-07-02",
            "--to",
            "2026-07-01",
        )
        self.assertEqual(2, code, output)


class ImportTests(Base):
    # Verifies re-importing the same statement workbook is classified as DUPLICATE and loads no extra rows.
    def test_same_file_twice_adds_nothing(self):
        self.statement()
        self.env.run("statement.xlsx")
        self.assertEqual("DUPLICATE", self.env.run("statement.xlsx").status)

    # Verifies legacy rows with NULL bank source still participate in duplicate detection.
    def test_rows_without_source_still_block_duplicates(self):
        self.statement()
        self.env.run("statement.xlsx")
        self.repo._execute("UPDATE statement_transaction SET source=NULL")
        self.assertEqual("DUPLICATE", self.env.run("statement.xlsx").status)

    # Verifies an invalid workbook with a very long filename is still rejected and quarantined cleanly.
    def test_long_file_name_is_still_quarantined(self):
        name = "s" * 120 + ".xlsx"  # short enough for Windows path limits
        (self.env.inbox / name).write_bytes(b"not a workbook")
        self.assertEqual("REJECTED", self.env.run(name).status)
        self.assertEqual(1, len(list(self.env.quarantine.glob("*.error"))))

    # Verifies _error_name truncates multi-byte stems within filesystem byte limits while keeping the run GUID.
    def test_error_name_is_bounded_and_keeps_run_id(self):
        name = _error_name(self.env.inbox / ("é" * 200 + ".xlsx"), "", "", "guid")
        self.assertLess(len((name + ".reason").encode()), 256)
        self.assertTrue(name.endswith("_unknown-dates_guid.xlsx.error"))

    # Verifies watch_inbox rejects an unconfigured bank name before moving or processing inbox files.
    def test_watcher_refuses_unknown_bank_before_touching_files(self):
        path = self.statement()
        settings = self.env.settings()
        with self.assertRaises(BseError):
            watch_inbox(
                settings, self.env.context(settings), bank="Other", environ=self.env.environ
            )
        self.assertTrue(path.is_file())

    # Verifies watch_inbox processes a stable file and stores the resolved bank source hash on loaded rows.
    def test_watcher_loads_with_bank_name(self):
        self.statement()
        settings = self.env.settings()
        with (
            mock.patch("bse.watcher.time.sleep", side_effect=[None, KeyboardInterrupt]),
            redirect_stdout(io.StringIO()),
            self.assertRaises(KeyboardInterrupt),
        ):
            watch_inbox(
                settings, self.env.context(settings), bank="MONTEPIO", environ=self.env.environ
            )
        self.assertEqual([(1,)], self.env.sql("SELECT COUNT(source) FROM statement_transaction"))


class CommandTests(Base):
    def ok(self, *argv):
        code, output = self.cli(*argv)
        self.assertEqual(0, code, output)
        return output

    # Verifies end-to-end CLI CRUD commands for categories, rules, sharing, budget items, income and categories list.
    def test_category_rule_share_and_budget_commands(self):
        self.budget()
        self.ok("category", "add", "Pets")
        self.ok("category", "rename", "Pets", "--to", "Animals")
        self.ok("category", "move", "Animals", "--parent", "Health")
        self.assertIn("Animals", self.ok("category", "list"))
        self.ok("category", "delete", "Animals")
        self.ok("rule", "set", "lidl", "--merchant", "LIDL", "--category", "Power")
        self.assertIn("LIDL", self.ok("rule", "list"))
        self.ok("rule", "delete", "lidl")
        self.ok("share", "category", "Health", "--multiplier", "2")
        self.ok("share", "item", "Health", "Visits", "--inherit")
        self.assertIn("Visits", self.ok("share", "list"))
        self.ok(
            "budget",
            "item",
            "add",
            "--description",
            "Gas",
            "--major",
            "Utility",
            "--minor",
            "Power",
            "--frequency",
            "Monthly",
            "--amount",
            "10.50",
        )
        item = self.env.sql("SELECT budget_item_id FROM budget_item WHERE description='Gas'")[0][0]
        self.ok("budget", "item", "change", str(item), "--amount", "11")
        self.assertIn("1100", self.ok("budget", "item", "list"))
        self.ok("budget", "item", "delete", str(item))
        self.ok("budget", "income", "add", "--description", "Pay", "--amount", "5")
        self.ok("budget", "income", "change", "1", "--description", "Salary")
        self.assertIn("Salary", self.ok("budget", "income", "list"))
        self.ok("budget", "income", "delete", "1")
        self.assertIn("Utility", self.ok("budget", "categories", "list"))

    # Verifies invalid numeric amounts, missing item IDs, duplicate categories and unknown banks are rejected by CLI.
    def test_bad_input_is_rejected(self):
        self.budget()
        for amount in ("abc", "-1", "1.005"):
            code, _ = self.cli(
                "budget", "income", "add", "--description", "x", f"--amount={amount}"
            )
            self.assertNotEqual(0, code, amount)
        for argv in (
            ("budget", "item", "change", "999"),
            ("category", "add", "Utility"),
            ("db", "backfill-source", "--bank", "Other"),
        ):
            self.assertNotEqual(0, self.cli(*argv)[0], argv)
        self.assertEqual([(0,)], self.env.sql("SELECT COUNT(*) FROM budget_income"))


if __name__ == "__main__":
    unittest.main()
