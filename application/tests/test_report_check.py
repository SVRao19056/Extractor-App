import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

import openpyxl
from helpers import Env

from bse import report_workbook
from bse.errors import BseError
from bse.persistence import open_repository
from bse.report_check import check_report


def report(path, *, grocery_total=15.0):
    """A small report with hand-worked figures: 10.00 Food (under Grocery), 5.00 Cash, 90.00 deposit."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Period"
    for column, value in enumerate(
        [
            "DATA MOV.",
            None,
            None,
            None,
            "Category",
            "Amount",
            None,
            None,
            "Positive",
            None,
            "Grocery",
        ],
        start=1,
    ):
        ws.cell(8, column, value)
    rows = [
        (date(2026, 1, 2), "Food", -10, 10, 10),
        (date(2026, 1, 3), "Cash", -5, 5, "-"),
        (date(2026, 1, 4), "Income", 90, 0, "-"),
    ]
    for number, (day, category, amount, positive, column) in enumerate(rows, start=9):
        for index, value in ((1, day), (5, category), (6, amount), (9, positive), (11, column)):
            ws.cell(number, index, value)
    ws["A12"], ws["I12"], ws["K12"] = "Totals", 15, 10
    ws["G4"] = 10
    ws["C16"], ws["C17"], ws["F17"] = "Spend not in a Major Category", "Cash", 5
    ws["G13"], ws["H13"], ws["H14"] = "Total shared \nexpense", grocery_total, grocery_total / 2
    cats = wb.create_sheet("Categories")
    cats.append(["Major Category", "Minor Category", "Parent Major Category"])
    cats.append(["Grocery", "Food", "Grocery"])
    income = wb.create_sheet("Income Deposited")
    income.append(["Date", "Description", "Category", "Amount"])
    income.append(["2026-01-04", "x", "-", 90])
    income.append(["Total", None, None, 90])
    rolling = wb.create_sheet("Rolling Income Expenditure")
    rolling["B3"] = "Grocery"
    for row, label in ((5, "Current month (Jan)"), (6, "Total till date")):
        rolling.cell(row, 1, label)
        rolling.cell(row, 2, 10)
        rolling.cell(row, 3, 90)
    wb.save(path)
    return path


class ReportCheckTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "r.xlsx"

    def failed(self, **kwargs):
        return [name for name, passed, _ in check_report(self.path, **kwargs) if passed is False]

    # Verifies a consistent synthetic report passes all reconciliation checks with --all-transactions.
    def test_correct_report_passes(self):
        report(self.path)
        self.assertEqual([], self.failed(all_transactions=True))

    # Verifies tampering with each key total or column cell triggers the corresponding named check failure.
    def test_each_wrong_figure_is_named(self):
        for sheet, cell, expected in (
            ("Period", "I9", "positive amount"),
            ("Period", "K12", "Totals row"),
            ("Period", "G4", "row 4"),
            ("Period", "F17", "Spend not"),
            ("Income Deposited", "D3", "Income Deposited total"),
            ("Rolling Income Expenditure", "B6", "month rows"),
        ):
            report(self.path)
            wb = openpyxl.load_workbook(self.path)
            wb[sheet][cell] = 999
            wb.save(self.path)
            self.assertTrue(
                any(expected in name for name in self.failed(all_transactions=True)), cell
            )

    # Verifies partial reports skip (None) the full-history transaction reconciliation check.
    def test_partial_report_skips_the_whole_history_check(self):
        report(self.path)
        self.assertIn(None, [passed for _, passed, _ in check_report(self.path)])

    # Verifies an unrelated workbook without a transaction tab raises BseError.
    def test_unrelated_workbook_is_rejected(self):
        openpyxl.Workbook().save(self.path)
        with self.assertRaises(BseError):
            check_report(self.path)

    # Verifies corrupt workbook, missing Totals/rolling rows, non-numeric rows, missing Income tab and outline levels.
    def test_report_check_edge_cases(self):
        # Corrupt / unreadable workbook
        self.path.write_bytes(b"not-a-zip")
        with self.assertRaises(BseError) as raised:
            check_report(self.path)
        self.assertEqual(raised.exception.code, "E-FILE-FORMAT")

        # Period tab missing Totals row
        wb = openpyxl.Workbook()
        ws = wb.active
        ws["A8"], ws["K8"] = "DATA MOV.", "Grocery"
        wb.save(self.path)
        with self.assertRaises(BseError) as raised:
            check_report(self.path)
        self.assertEqual(raised.exception.code, "E-FILE-FORMAT")

        # Rolling tab missing 'Total till date'
        report(self.path)
        wb = openpyxl.load_workbook(self.path)
        wb["Rolling Income Expenditure"]["A6"] = "Other"
        wb.save(self.path)
        with self.assertRaises(BseError) as raised:
            check_report(self.path)
        self.assertEqual(raised.exception.code, "E-FILE-FORMAT")

        # Non-numeric row skipped, blank line terminates unplaced, Income Deposited missing (SKIP),
        # and monthly budget section with outline levels
        report(self.path)
        wb = openpyxl.load_workbook(self.path)
        period = wb["Period"]
        period.insert_rows(10)
        period["A10"], period["F10"] = "Note", "not-a-number"
        period["A13"] = "Totals"  # shifted down by 1 row
        rolling = wb["Rolling Income Expenditure"]
        rolling["A10"], rolling["D10"], rolling["F10"] = "Category", "Monthly", "Budget"
        rolling["A11"], rolling["D11"], rolling["F11"] = "Grocery", 100, 100
        rolling["A12"], rolling["D12"], rolling["F12"] = "Food", 60, 60
        rolling.row_dimensions[12].outlineLevel = 1
        rolling["A13"], rolling["D13"], rolling["F13"] = "Total", 100, 100
        del wb["Income Deposited"]
        wb.save(self.path)
        results = dict((name, passed) for name, passed, _ in check_report(self.path))
        self.assertIsNone(results["Income Deposited"])
        self.assertTrue(results["Monthly budget total"])
        self.assertTrue(results["No category is smaller than the sum of its sub-categories"])


class VerifiedReportTests(unittest.TestCase):
    """The application must not report success for a report that does not reconcile."""

    def setUp(self):
        self.env = Env()
        self.addCleanup(self.env.cleanup)
        self.env.migrate()
        repo = open_repository(self.env.settings().database)
        self.addCleanup(repo.close)
        repo._execute("INSERT INTO category (name,name_key) VALUES ('Grocery','grocery')")
        self.env.workbook()
        self.env.run("statement.xlsx")
        self.template = self.env.tmp / "template.xlsx"
        wb = openpyxl.Workbook()
        wb.active.title = "Rolling Income Expenditure"
        wb.create_sheet("Period")["A8"] = "DATA MOV."
        wb.save(self.template)

    def generate(self):
        return report_workbook.create_verified_report(
            self.env.db, self.template, self.env.tmp / "out.xlsx"
        )

    # Verifies create_verified_report keeps the target filename when all verification checks pass.
    def test_good_report_is_verified_and_keeps_its_name(self):
        path, results = self.generate()
        self.assertEqual("out.xlsx", path.name)
        self.assertEqual([], [name for name, passed, _ in results if passed is False])
        self.assertIn(
            "Every database transaction for the period is listed", [r[0] for r in results]
        )

    # Verifies create_verified_report renames a failing report to *-FAILED.xlsx and removes the unverified file.
    def test_wrong_report_is_set_aside(self):
        original = report_workbook.create_report

        def corrupted(*args, **kwargs):
            path = original(*args, **kwargs)
            wb = openpyxl.load_workbook(path)
            next(ws for ws in wb.worksheets if ws["A8"].value == "DATA MOV.")["G4"] = 12345
            wb.save(path)
            return path

        with mock.patch.object(report_workbook, "create_report", corrupted):
            path, results = self.generate()
        self.assertEqual("out-FAILED.xlsx", path.name)
        self.assertFalse((self.env.tmp / "out.xlsx").exists())
        self.assertIn(False, [passed for _, passed, _ in results])

    # Verifies an explicit empty date range still passes automatic report verification.
    def test_entered_range_without_transactions_is_still_verified(self):
        path, results = report_workbook.create_verified_report(
            self.env.db, self.template, self.env.tmp / "none.xlsx", "2000-01-01", "2000-01-31"
        )
        self.assertEqual("none.xlsx", path.name)
        self.assertEqual([], [name for name, passed, _ in results if passed is False])


if __name__ == "__main__":
    unittest.main()
