import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

import openpyxl

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from bse.report_workbook import create_report


class ReportWorkbookTests(unittest.TestCase):
    def test_generated_summary_is_materialized_and_bordered(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            database = root / "report.sqlite3"
            connection = sqlite3.connect(database)
            connection.executescript(
                "CREATE TABLE statement_transaction (movement_date TEXT, description TEXT, amount_minor INTEGER);"
                "CREATE TABLE budget_item (major_category TEXT, amount_per_frequency_minor INTEGER,"
                "payment_frequency TEXT, active INTEGER);"
                "CREATE TABLE budget_category (major_category TEXT, shared_budget_minor INTEGER);"
            )
            connection.execute(
                "INSERT INTO statement_transaction VALUES (?, ?, ?)",
                ("2026-12-01", "COMPRA CONTINENTE", -1234))
            connection.execute(
                "INSERT INTO budget_item VALUES (?, ?, ?, ?)",
                ("Grocery", 20000, "Monthly", 1))
            connection.execute(
                "INSERT INTO budget_category VALUES (?, ?)",
                ("Grocery", 40000))
            connection.commit()
            connection.close()

            template = root / "template.xlsx"
            workbook = openpyxl.Workbook()
            workbook.active.title = "Rolling Income Expenditure"
            workbook.create_sheet("Rules")
            workbook.save(template)

            output = root / "report.xlsx"
            create_report(database, template, output)
            generated = openpyxl.load_workbook(output, data_only=False)

            rolling = generated["Rolling Income Expenditure"]
            self.assertEqual("Current month (Dec)", rolling["A5"].value)
            self.assertEqual("Current", rolling["B4"].value)
            self.assertEqual("Budgeted", rolling["C4"].value)
            self.assertEqual("YTD", rolling["D4"].value)
            self.assertEqual("Tax", rolling["T3"].value)
            self.assertEqual("Satin Expense", rolling["W3"].value)
            self.assertEqual("US Related", rolling["Z3"].value)
            self.assertEqual("Entertainment", rolling["AC3"].value)
            self.assertEqual("center", rolling["B3"].alignment.horizontal)
            self.assertIsNone(rolling["A16"].value)
            budget_row = 6
            self.assertEqual("N/A", rolling["N6"].value)
            self.assertEqual(400, rolling["O6"].value)
            self.assertEqual("N/A", rolling["P6"].value)
            self.assertEqual(12.34, rolling["N5"].value)
            self.assertAlmostEqual(387.66, rolling["O5"].value)
            self.assertEqual("C6EFCE", rolling["O5"].fill.fgColor.rgb[-6:])
            formula_count = sum(
                cell.data_type == "f"
                for sheet in generated
                for row in sheet.iter_rows()
                for cell in row
            )
            self.assertEqual(0, formula_count)
            self.assertEqual("thin", rolling["A1"].border.left.style)
            self.assertEqual("666666", rolling["A1"].border.left.color.rgb[-6:])


if __name__ == "__main__":
    unittest.main()
