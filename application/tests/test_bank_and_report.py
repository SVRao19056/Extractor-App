import os
import sys
import unittest

import openpyxl

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.dirname(__file__))

from helpers import Env

from bse import headings
from bse.bank import resolve_bank, source_hash
from bse.errors import BseError
from bse.period_sheet import period_title
from bse.persistence import open_repository
from bse.pipeline import run_extract
from bse.privacy.hasher import PiiHasher
from bse.report_workbook import _report_range, _write_original


class BankSourceTests(unittest.TestCase):
    def setUp(self):
        self.env = Env()
        self.addCleanup(self.env.cleanup)
        self.env.migrate()

    def extract(self, bank):
        settings = self.env.settings()
        return run_extract(
            settings,
            self.env.context(settings),
            "statement.xlsx",
            bank=bank,
            environ=self.env.environ,
        )

    # Verifies resolve_bank matches configured names case-insensitively and rejects unknown, ambiguous or empty configs.
    def test_name_matching(self):
        self.assertEqual("Montepio", resolve_bank(("Montepio",), "  MONTEPIO "))
        self.assertEqual("Montepio", resolve_bank(("Montepio",)))
        for configured, given in ((("Montepio",), "Other"), (("A", "B"), None), ((), None)):
            with self.assertRaises(BseError):
                resolve_bank(configured, given)

    # Verifies extracted transactions store a keyed HMAC hash of the bank source that changes with the key.
    def test_hash_is_stored_and_keyed(self):
        self.env.workbook()
        self.assertEqual("COMPLETED", self.extract("montepio").status)
        stored = self.env.sql("SELECT DISTINCT source FROM statement_transaction")
        first = source_hash(PiiHasher(bytes([1]) * 32, "ktest1"), "Montepio")
        other = source_hash(PiiHasher(bytes([9]) * 32, "ktest1"), "Montepio")
        self.assertEqual([(first,)], stored)
        self.assertNotEqual(first, other)

    # Verifies an unrecognised bank name fails without loading rows or moving the inbox workbook.
    def test_unknown_bank_saves_nothing_and_keeps_the_file(self):
        path = self.env.workbook()
        with self.assertRaises(BseError):
            self.extract("Other")
        self.assertTrue(path.is_file())
        self.assertEqual([(0,)], self.env.sql("SELECT COUNT(*) FROM statement_transaction"))

    # Verifies _report_range defaults/overrides and that _write_original populates the Original Transactions tab.
    def test_range_and_original_tab(self):
        self.env.workbook()
        self.extract(None)
        repo = open_repository(self.env.settings().database)
        repo.connect()
        self.addCleanup(repo.close)
        self.assertEqual(("2026-11-16", "2026-11-24"), _report_range(repo, None, None)[2:])
        self.assertEqual(
            ("2026-11-01", "2026-11-30"), _report_range(repo, "2026-11-01", "2026-11-30")[2:]
        )
        wb = openpyxl.Workbook()
        wb.active.title = "Uploaded statement"
        wb.active["A3"] = "DATA MOV."
        ws = _write_original(wb, repo, "2026-11-17", "2026-11-18", {})
        self.assertEqual(["Original Transactions"], wb.sheetnames)
        self.assertEqual(
            ["2026-11-17", "2026-11-17", "2026-11-18"],
            [r[0] for r in ws.iter_rows(min_row=3, values_only=True)],
        )


class TitleTests(unittest.TestCase):
    # Verifies period_title formats same-year and cross-year tab names within Excel's 31-character limit.
    def test_tab_names(self):
        self.assertEqual("Nov 24 to Dec 6", period_title("2026-11-24", "2026-12-06"))
        cross = period_title("2026-12-28", "2027-01-10")
        self.assertEqual("Dec 28 2026 to Jan 10 2027", cross)
        self.assertLessEqual(len(cross), 31)

    # Verifies headings.write adds the period heading once and remove_added cleanly strips it on template reuse.
    def test_heading_is_added_once(self):
        ws = openpyxl.Workbook().active
        ws.title = "Rules"
        ws.append(["Keyword"])
        period = "1 Dec 2026 to 2 Dec 2026"
        headings.write(ws, period, False)
        headings.remove_added(ws)
        headings.write(ws, period, False)
        self.assertEqual([f"Rules: {period}", "Keyword"], [c.value for c in ws["A"]])

    # Verifies shifting the top row for headings preserves and updates merged cell ranges accurately.
    def test_heading_shift_moves_merged_ranges(self):
        ws = openpyxl.Workbook().active
        ws.title = "Merged"
        ws["A1"], ws["A2"] = "Title", "Header"
        ws.merge_cells("A2:C2")
        period = "1 Dec 2026 to 2 Dec 2026"
        headings.write(ws, period, False)
        self.assertIn("A3:C3", {str(r) for r in ws.merged_cells.ranges})
        headings.remove_added(ws)
        self.assertIn("A2:C2", {str(r) for r in ws.merged_cells.ranges})


if __name__ == "__main__":
    unittest.main()
