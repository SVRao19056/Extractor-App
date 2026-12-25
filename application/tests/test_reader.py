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

    # Verifies guard, check_file, read_rows, check_cells and sha256_file succeed on a valid synthetic workbook.
    def test_guard_read_hash_and_cells(self):
        path = self.workbook()
        guarded = guard(path.name, self.inbox, self.limits)
        self.assertEqual(guarded, path.resolve())
        check_file(path, self.limits)
        rows = read_rows(path, self.limits, header_row=1)
        self.assertEqual(rows[0][:2], ("name", "value"))
        check_cells(rows, self.limits)
        self.assertEqual(len(sha256_file(path)), 64)

    # Verifies path traversal, non-xlsx format and oversized cell text are rejected with typed error codes.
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

    # Verifies zip entry/size/corrupt checks, trailing empty row trimming, defusedxml guard and openpyxl/sheet errors.
    def test_zip_and_read_rows_errors_and_trailing_empty_rows(self):
        import zipfile
        from unittest.mock import patch

        many = self.inbox / "many.xlsx"
        with zipfile.ZipFile(many, "w") as zf:
            for i in range(5):
                zf.writestr(f"f{i}.xml", b"<a/>")
        with self.assertRaises(BseError) as raised:
            check_file(many, {**self.limits, "max_zip_entries": 2})
        self.assertEqual(raised.exception.code, "E-FILE-STRUCTURE")

        big = self.inbox / "big.xlsx"
        with zipfile.ZipFile(big, "w") as zf:
            zf.writestr("a.xml", b"x" * 200)
        with self.assertRaises(BseError) as raised:
            check_file(big, {**self.limits, "max_uncompressed_bytes": 50})
        self.assertEqual(raised.exception.code, "E-FILE-STRUCTURE")

        badzip = self.inbox / "badzip.xlsx"
        badzip.write_bytes(b"PK\x03\x04not-a-real-zip")
        with self.assertRaises(BseError) as raised:
            check_file(badzip, self.limits)
        self.assertEqual(raised.exception.code, "E-FILE-STRUCTURE")

        trailing = self.inbox / "trailing.xlsx"
        wb = openpyxl.Workbook()
        wb.active.append(["a", "b"])
        wb.active.append([None, "   "])
        wb.save(trailing)
        rows = read_rows(trailing, self.limits, header_row=1)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][:2], ("a", "b"))

        with patch("openpyxl.xml.DEFUSEDXML", False):
            with self.assertRaises(BseError) as raised:
                read_rows(trailing, self.limits, header_row=1)
            self.assertEqual(raised.exception.code, "E-CFG-MISSING")

        with patch("openpyxl.load_workbook", side_effect=RuntimeError("corrupt")):
            with self.assertRaises(BseError) as raised:
                read_rows(trailing, self.limits, header_row=1)
            self.assertEqual(raised.exception.code, "E-FILE-STRUCTURE")

        class BrokenSheet:
            def iter_rows(self, **_kw):
                raise RuntimeError("boom")

        class BrokenWorkbook:
            worksheets = [BrokenSheet()]

            def close(self):
                pass

        with patch("openpyxl.load_workbook", return_value=BrokenWorkbook()):
            with self.assertRaises(BseError) as raised:
                read_rows(trailing, self.limits, header_row=1)
            self.assertEqual(raised.exception.code, "E-FILE-STRUCTURE")


if __name__ == "__main__":
    unittest.main()
