import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.dirname(__file__))

from helpers import Env


class ErrorFilenameTests(unittest.TestCase):
    def setUp(self):
        self.env = Env()
        self.addCleanup(self.env.cleanup)
        self.env.migrate()

    def rejected_name(self, **kw):
        self.env.workbook(**kw)
        result = self.env.run("statement.xlsx")
        self.assertEqual(result.status, "REJECTED")
        names = [p.name for p in self.env.quarantine.glob("*.error")]
        self.assertEqual(len(names), 1)
        self.assertTrue((self.env.quarantine / (names[0] + ".reason")).is_file())
        return names[0], result.run_id

    # Verifies quarantined error filenames include the statement date range followed by the run GUID.
    def test_name_has_date_range_then_guid(self):
        name, run_id = self.rejected_name(currency="USD")
        self.assertEqual(name, f"statement_2026-11-15_to_2026-11-24_{run_id}.xlsx.error")

    # Verifies the statement date range is preserved in the error filename even when table headings are invalid.
    def test_dates_kept_when_headings_are_wrong(self):
        name, run_id = self.rejected_name(headings=["A", "B", "C", "D", "E"])
        self.assertEqual(name, f"statement_2026-11-15_to_2026-11-24_{run_id}.xlsx.error")

    # Verifies unreadable files fall back to 'unknown-dates' in their quarantined error filename.
    def test_unreadable_file_uses_unknown_dates(self):
        (self.env.inbox / "statement.xlsx").write_bytes(b"not a workbook")
        result = self.env.run("statement.xlsx")
        expected = f"statement_unknown-dates_{result.run_id}.xlsx.error"
        self.assertTrue((self.env.quarantine / expected).is_file())


if __name__ == "__main__":
    unittest.main()
