import os
import sys
import tempfile
import unittest
from pathlib import Path

import openpyxl

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from bse.errors import BseError
from bse.reader import check_cells, check_file, guard, read_rows, sha256_file


class ReaderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.inbox = self.root / "inbox"
        self.inbox.mkdir()
        self.limits = {
            "max_file_bytes": 1024 * 1024,
            "max_zip_entries": 100,
            "max_compression_ratio": 100,
            "max_uncompressed_bytes": 10 * 1024 * 1024,
            "max_rows": 100,
            "max_columns": 20,
            "max_cell_chars": 100,
        }

    def tearDown(self):
        self.tmp.cleanup()

    def workbook(self, name="statement.xlsx"):
        path = self.inbox / name
        wb = openpyxl.Workbook()
        wb.active.append(["name", "value"])
        wb.active.append(["test", 1])
        wb.save(path)
        return path

    def test_guard_read_hash_and_cells(self):
        path = self.workbook()
        guarded = guard(path.name, self.inbox, self.limits)
        self.assertEqual(guarded, path.resolve())
        check_file(path, self.limits)
        rows = read_rows(path, self.limits, header_row=1)
        self.assertEqual(rows[0][:2], ("name", "value"))
        check_cells(rows, self.limits)
        self.assertEqual(len(sha256_file(path)), 64)

    def test_reader_rejections(self):
        path = self.workbook("statement.xlsx")
        with self.assertRaises(BseError) as raised:
            guard("../statement.xlsx", self.inbox, self.limits)
        self.assertEqual(raised.exception.code, "E-FILE-PATH")

        wrong = self.inbox / "statement.xls"
        wrong.write_text("not xlsx", encoding="utf-8")
        with self.assertRaises(BseError) as raised:
            check_file(wrong, self.limits)
        self.assertEqual(raised.exception.code, "E-FILE-FORMAT")

        with self.assertRaises(BseError) as raised:
            check_cells([["x" * (self.limits["max_cell_chars"] + 1)]], self.limits)
        self.assertEqual(raised.exception.code, "E-PARSE-TOO-LONG")


if __name__ == "__main__":
    unittest.main()
