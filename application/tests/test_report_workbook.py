import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

import openpyxl

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from helpers import Env

from bse.report_workbook import create_report


class ReportWorkbookTests(unittest.TestCase):
    # Verifies generated reports materialize rolling/budget values with zero formulas, variance fills and borders.
    def test_generated_summary_is_materialized_and_bordered(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            env = Env()
            self.addCleanup(env.cleanup)
            env.migrate()
            database = env.db
            connection = sqlite3.connect(database)
            connection.executescript(
                "INSERT INTO category (name, name_key, sort_order) VALUES ('Grocery', 'grocery', 0);"
                "INSERT INTO budget_category (major_category, minor_category, shared_budget_minor)"
                " VALUES ('Grocery', 'Food', 40000);"
                "INSERT INTO budget_item (description,major_category,minor_category,payment_frequency,"
                "amount_per_frequency_minor,currency_code) VALUES ('Shop','Grocery','Food','Monthly',20000,'EUR');"
                "INSERT INTO category_sharing (category_key, multiplier) VALUES ('grocery', 2);"
                "INSERT INTO vendor_rule (line_no, pattern, category) VALUES (0, 'CONTINENTE', 'Grocery');"
            )
            connection.execute(
                "INSERT INTO statement_transaction (statement_id,row_no,movement_date,value_date,description,"
                "amount_minor,ledger_balance_minor,row_fingerprint) VALUES ('s',1,'2026-12-01','2026-12-01','COMPRA CONTINENTE',-1234,0,'f')"
            )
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
            self.assertEqual("YTD", rolling["C4"].value)
            self.assertNotIn("Budgeted", [c.value for c in rolling[4]])
            self.assertEqual("Total till date", rolling["A6"].value)
            self.assertEqual("Monthly budget", rolling["A11"].value)
            self.assertEqual("Grocery", rolling["A13"].value)
            self.assertEqual(400, rolling["F13"].value)
            self.assertEqual(12.34, rolling["B5"].value)
            self.assertAlmostEqual(387.66, rolling["C5"].value)
            self.assertEqual("C6EFCE", rolling["C5"].fill.fgColor.rgb[-6:])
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
