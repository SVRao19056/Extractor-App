import unittest

import openpyxl

from helpers import Env

from bse import budget, categories, summary
from bse.persistence import open_repository
from bse.report_workbook import create_report


def workbook(path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Any masters tab"
    ws.append(["Major Category", "Minor Category", "Parent Major Category", "Payment Frequency"])
    ws.append(["Utility", "Power", "Utility"])
    ws.append(["Health", "Doctor", "Health"])
    ws.append([None, "Pharmacy\n & Meds", "Health "])
    for title, power in (("This year", 252), ("Next year", 300)):
        plan = wb.create_sheet(title)
        plan.append(["12-Month Mean EUR/USD Rate"])
        plan.append([1.15])
        plan.append(["Item Description", "Major Category", "Minor Category", "Payment Frequency",
                     "Amt\n per Freq (€)"])
        plan.append(["Visits", "Health", "Doctor", "Yearly", 1200])
        plan.append(["Meds", "Health", "Pharmacy\n & Meds", "Bi-Yearly", 60])
        plan.append(["Power", "Utility", "Power", "Monthly", power])
        plan.append(["Total"])
        plan.append(["Major Category", "Monthly Total (€)", "Shared Budget"])
        plan.append(["Utility", power, power * 2])
        plan.append(["Health", 110])
    wb.save(path)
    return path


class BudgetTests(unittest.TestCase):
    def setUp(self):
        self.env = Env()
        self.addCleanup(self.env.cleanup)
        self.env.migrate()
        self.repo = open_repository(self.env.settings().database)
        self.addCleanup(self.repo.close)
        self.book = workbook(self.env.tmp / "budget.xlsx")
        budget.import_workbook(self.repo, self.book, "EUR")

    def test_masters_come_only_from_the_import(self):
        self.assertEqual(["Utility", "Health"], budget.major_categories(self.repo))
        self.assertEqual("Health", budget.rollup(self.repo)("pharmacy & meds"))

    def test_computed_totals_shared_rule_and_dollars(self):
        rows = {r["major"]: r for r in budget.category_budgets(self.repo)}
        self.assertEqual(110.0, rows["Health"]["monthly"])
        self.assertIsNone(rows["Health"]["shared"])
        self.assertEqual(110.0, rows["Health"]["budget"])
        self.assertEqual((252.0, 504.0), (rows["Utility"]["monthly"], rows["Utility"]["budget"]))
        self.assertEqual(127, rows["Health"]["dollars"])  # 115 + 12, rounded up per item

    def test_each_tab_is_a_separate_plan(self):
        rows = {r["major"]: r for r in budget.category_budgets(self.repo, "Next year")}
        self.assertEqual((300.0, 600.0), (rows["Utility"]["monthly"], rows["Utility"]["budget"]))
        with self.assertRaises(budget.BseError):
            budget.items(self.repo, "Missing")

    def test_report_columns_follow_the_master(self):
        template = self.env.tmp / "template.xlsx"
        wb = openpyxl.Workbook()
        wb.active.title = "Rolling Income Expenditure"
        wb.save(template)
        out = openpyxl.load_workbook(create_report(self.env.db, template, self.env.tmp / "out.xlsx"))
        rolling = out["Rolling Income Expenditure"]
        self.assertEqual(["Utility", "Health"], [c.value for c in rolling[3] if c.value])
        rows = {r[0]: r for r in out["Category Expense Breakdown"].iter_rows(min_row=4, values_only=True)}
        self.assertEqual(127, rows["Health"][3])
        self.assertEqual(504, rows["Utility"][6])

    def test_import_does_not_overwrite_edits_unless_asked(self):
        categories.rename_major(self.repo, "Utility", "Bills")
        with self.assertRaises(budget.BseError):
            budget.import_workbook(self.repo, self.book, "EUR")
        self.assertIn("Bills", budget.major_categories(self.repo))

    def test_crud_changes_show_in_the_summary(self):
        categories.add_major(self.repo, "Travel", 1)
        categories.rename_major(self.repo, "Utility", "Bills")
        data = summary.rolling_summary(self.repo)
        self.assertEqual(["Travel", "Bills", "Health"], data["columns"])
        self.assertEqual(504.0, {r["major"]: r["budget"] for r in data["budgets"]}["Bills"])
        categories.move_major(self.repo, "Travel", 3)
        categories.delete_major(self.repo, "Travel")
        self.assertEqual(["Bills", "Health"], summary.rolling_summary(self.repo)["columns"])

    def test_delete_in_use_needs_a_destination(self):
        with self.assertRaises(budget.BseError):
            categories.delete_major(self.repo, "Utility")
        categories.delete_major(self.repo, "Utility", move_to="Health")
        rows = budget.category_budgets(self.repo)
        self.assertEqual(["Health"], [r["major"] for r in rows])
        self.assertEqual(362.0, rows[0]["monthly"])

    def test_minor_crud_keeps_items_attached(self):
        categories.add_minor(self.repo, "Dental", "Health")
        categories.update_minor(self.repo, "Dental", new_name="Teeth", major="Utility")
        self.assertEqual("Utility", budget.rollup(self.repo)("Teeth"))
        categories.delete_minor(self.repo, "Teeth")
        categories.update_minor(self.repo, "Doctor", new_name="GP")
        self.assertEqual([("GP",), ("GP",)], self.repo._execute(
            "SELECT minor_category FROM budget_item WHERE description='Visits'"))
        with self.assertRaises(budget.BseError):
            categories.delete_minor(self.repo, "GP")

    def test_invalid_workbook_changes_nothing(self):
        wb = openpyxl.load_workbook(self.book)
        wb["This year"]["D4"] = "Daily"
        wb.save(self.book)
        with self.assertRaises(budget.BseError):
            budget.import_workbook(self.repo, self.book, "EUR", replace=True)
        self.assertEqual(3, len(budget.items(self.repo)))


if __name__ == "__main__":
    unittest.main()
