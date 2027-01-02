import contextlib
import io
import unittest

import openpyxl
from helpers import Env

from bse import budget, categories, summary
from bse.cli import statement_range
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
        plan.append(
            [
                "Item Description",
                "Major Category",
                "Minor Category",
                "Payment Frequency",
                "Amt\n per Freq (€)",
            ]
        )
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

    # Verifies major categories and minor-to-major rollup come strictly from the imported budget workbook.
    def test_masters_come_only_from_the_import(self):
        self.assertEqual(["Utility", "Health"], budget.major_categories(self.repo))
        self.assertEqual("Health", budget.rollup(self.repo)("pharmacy & meds"))

    # Verifies monthly totals, shared budget multipliers and rounded-up USD conversion are computed accurately.
    def test_computed_totals_shared_rule_and_dollars(self):
        rows = {r["major"]: r for r in budget.category_budgets(self.repo)}
        self.assertEqual(110.0, rows["Health"]["monthly"])
        self.assertIsNone(rows["Health"]["shared"])
        self.assertEqual(110.0, rows["Health"]["budget"])
        self.assertEqual((252.0, 504.0), (rows["Utility"]["monthly"], rows["Utility"]["budget"]))
        self.assertEqual(127, rows["Health"]["dollars"])  # 115 + 12, rounded up per item

    # Verifies each plan tab is queried independently and requesting an unknown plan raises BseError.
    def test_each_tab_is_a_separate_plan(self):
        rows = {r["major"]: r for r in budget.category_budgets(self.repo, "Next year")}
        self.assertEqual((300.0, 600.0), (rows["Utility"]["monthly"], rows["Utility"]["budget"]))
        with self.assertRaises(budget.BseError):
            budget.items(self.repo, "Missing")

    # Verifies generated report summary columns and breakdown totals follow the imported category master.
    def test_report_columns_follow_the_master(self):
        template = self.env.tmp / "template.xlsx"
        wb = openpyxl.Workbook()
        wb.active.title = "Rolling Income Expenditure"
        wb.save(template)
        out = openpyxl.load_workbook(
            create_report(self.env.db, template, self.env.tmp / "out.xlsx")
        )
        rolling = out["Rolling Income Expenditure"]
        self.assertEqual(["Utility", "Health"], [c.value for c in rolling[3] if c.value])
        rows = {
            r[0]: r
            for r in out["Category Expense Breakdown"].iter_rows(min_row=4, values_only=True)
        }
        self.assertEqual(127, rows["Health"][3])
        self.assertEqual(504, rows["Utility"][6])

    # Verifies importing a budget workbook refuses to overwrite existing category edits without replace=True.
    def test_import_does_not_overwrite_edits_unless_asked(self):
        categories.rename(self.repo, "Utility", "Bills")
        with self.assertRaises(budget.BseError):
            budget.import_workbook(self.repo, self.book, "EUR")
        self.assertIn("Bills", budget.major_categories(self.repo))

    # Verifies multi-level category trees aggregate totals upward and forbid moving a node under its own branch.
    def test_parents_total_their_branches_at_any_depth(self):
        categories.add(self.repo, "Specialists", parent="Doctor")
        categories.add(self.repo, "Dental", parent="Specialists")
        self.repo._execute(
            "INSERT INTO budget_category (major_category,minor_category) VALUES ('Health','Dental')"
        )
        self.repo._execute(
            "INSERT INTO budget_item (description,major_category,minor_category,payment_frequency,"
            "amount_per_frequency_minor,currency_code) VALUES ('Checkup','Health','Dental','Monthly',500,'EUR')"
        )
        nodes = {n["name"]: n for n in budget.budget_tree(self.repo)}
        self.assertEqual(3, nodes["Dental"]["depth"])
        self.assertEqual(
            [5.0, 5.0, 105.0, 115.0],
            [nodes[n]["monthly"] for n in ("Dental", "Specialists", "Doctor", "Health")],
        )
        self.assertEqual("Health", budget.rollup(self.repo)("Dental"))
        with self.assertRaises(budget.BseError):
            categories.move(self.repo, "Doctor", parent="Dental")

    # Verifies category add, rename and delete immediately update the rolling summary columns and budgets.
    def test_crud_changes_show_in_the_summary(self):
        categories.add(self.repo, "Travel", position=1)
        categories.rename(self.repo, "Utility", "Bills")
        data = summary.rolling_summary(self.repo)
        self.assertEqual(["Travel", "Bills", "Health"], data["columns"])
        self.assertEqual(504.0, {r["major"]: r["budget"] for r in data["budgets"]}["Bills"])
        categories.delete(self.repo, "Travel")
        self.assertEqual(["Bills", "Health"], summary.rolling_summary(self.repo)["columns"])

    # Verifies deleting in-use categories requires move_to and moving/renaming updates rolled-up totals and items.
    def test_moving_and_deleting_branches(self):
        with self.assertRaises(budget.BseError):
            categories.delete(self.repo, "Utility")
        categories.move(self.repo, "Power", parent="Health")
        self.assertEqual(
            362.0, {r["major"]: r["monthly"] for r in budget.category_budgets(self.repo)}["Health"]
        )
        categories.delete(self.repo, "Utility", move_to="Health")
        self.assertEqual(["Health"], budget.major_categories(self.repo))
        categories.rename(self.repo, "Doctor", "GP")
        self.assertEqual(
            [("GP",), ("GP",)],
            self.repo._execute("SELECT minor_category FROM budget_item WHERE description='Visits'"),
        )

    # Verifies the monthly budget lists each category once with only root categories visible when collapsed.
    def test_report_lists_each_category_once(self):
        template = self.env.tmp / "template.xlsx"
        wb = openpyxl.Workbook()
        wb.active.title = "Rolling Income Expenditure"
        wb.create_sheet("Categories")["A2"] = "stale"
        wb.save(template)
        out = openpyxl.load_workbook(
            create_report(self.env.db, template, self.env.tmp / "out.xlsx")
        )
        column = [c.value for c in out["Rolling Income Expenditure"]["A"] if c.value]
        listed = column[
            column.index("Category") + 1 : column.index("Total", column.index("Category"))
        ]
        rolling = out["Rolling Income Expenditure"]
        shown = [
            c.value
            for c in rolling["A"]
            if c.value in listed and not rolling.row_dimensions[c.row].hidden
        ]
        self.assertEqual(["Utility", "Health"], shown)  # only majors until a group is opened
        self.assertEqual(["Utility", "Power", "Health", "Doctor", "Pharmacy & Meds"], listed)
        self.assertEqual("Utility", out["Categories"]["A2"].value)

    # Verifies setting a sharing multiplier on one budget item doubles only that item in the category total.
    def test_one_shared_item_is_doubled_and_the_rest_are_not(self):
        budget.share_item(self.repo, "Health", "Visits", 2)
        health = {r["major"]: r for r in budget.category_budgets(self.repo)}["Health"]
        self.assertEqual(
            (110.0, 210.0, 210.0), (health["monthly"], health["shared"], health["budget"])
        )

    # Verifies per-item sharing overrides category defaults and survives re-imports and category renames.
    def test_item_setting_overrides_category_and_survives_import(self):
        budget.share_category(self.repo, "Health", 2)
        budget.share_item(self.repo, "Health", "Meds", 1)
        budget.import_workbook(self.repo, self.book, "EUR", replace=True)
        health = {r["major"]: r for r in budget.category_budgets(self.repo)}["Health"]
        self.assertEqual(210.0, health["shared"])
        categories.rename(self.repo, "Health", "Wellbeing")
        self.assertEqual(
            210.0,
            {r["major"]: r for r in budget.category_budgets(self.repo)}["Wellbeing"]["shared"],
        )

    # Verifies share_item rejects an item name that does not exist in the budget.
    def test_unknown_item_cannot_be_shared(self):
        with self.assertRaises(budget.BseError):
            budget.share_item(self.repo, "Health", "Nothing", 2)

    # Verifies statement_range reports zero rows before extraction and the loaded count afterwards.
    def test_report_command_refuses_a_database_without_transactions(self):
        self.assertEqual((0, None, None), statement_range(self.env.db))
        self.env.workbook()
        self.env.run("statement.xlsx")
        self.assertEqual(10, statement_range(self.env.db)[0])

    # Verifies a failing budget workbook import rolls back cleanly and leaves existing items intact.
    def test_invalid_workbook_changes_nothing(self):
        wb = openpyxl.load_workbook(self.book)
        wb["This year"]["D4"] = "Daily"
        wb.save(self.book)
        with self.assertRaises(budget.BseError):
            budget.import_workbook(self.repo, self.book, "EUR", replace=True)
        self.assertEqual(3, len(budget.items(self.repo)))

    # Verifies extra non-table tabs are skipped, supplements are imported and orphaned sharing emits a notice.
    def test_budget_import_supplements_extra_tab_and_orphaned_sharing(self):
        # Extra sheet without headings is ignored; supplements are imported; orphaned sharing prints a notice
        budget.share_item(self.repo, "Health", "Visits", 2)
        wb = openpyxl.load_workbook(self.book)
        wb.create_sheet("Notes").append(["just notes"])
        plan = wb["This year"]
        plan["A4"] = "Visits Renamed"
        wb["Next year"]["A4"] = "Visits Renamed"
        plan.append([])
        plan.append(["Name", "Tablet Count", "Total Cost (€)", "Daily Dosage"])
        plan.append(["Vitamin D", 60, 12.5, 1])
        plan.append([None, None, None, None])
        wb.save(self.book)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            counts = budget.import_workbook(self.repo, self.book, "EUR", replace=True)
        self.assertEqual(counts["supplements"], 1)
        self.assertIn("sharing setting has no matching budget item", out.getvalue())

    # Verifies missing tables, negative amounts, orphan parent categories, multipliers < 1 and unknown categories fail.
    def test_budget_validation_errors(self):
        # Empty / invalid budget workbook (missing category or item table)
        empty = self.env.tmp / "empty.xlsx"
        openpyxl.Workbook().save(empty)
        with self.assertRaises(budget.BseError) as raised:
            budget.import_workbook(self.repo, empty, "EUR", replace=True)
        self.assertEqual(raised.exception.code, "E-FILE-FORMAT")

        # Negative item amount
        neg = openpyxl.load_workbook(self.book)
        neg["This year"]["E4"] = -10
        neg_path = self.env.tmp / "neg.xlsx"
        neg.save(neg_path)
        with self.assertRaises(budget.BseError) as raised:
            budget.import_workbook(self.repo, neg_path, "EUR", replace=True)
        self.assertEqual(raised.exception.code, "E-BUDGET-AMOUNT")

        # Orphan parent category
        orphan = openpyxl.load_workbook(self.book)
        orphan["Any masters tab"].append([None, "GhostChild", "NoSuchParent"])
        orphan_path = self.env.tmp / "orphan.xlsx"
        orphan.save(orphan_path)
        with self.assertRaises(budget.BseError) as raised:
            budget.import_workbook(self.repo, orphan_path, "EUR", replace=True)
        self.assertEqual(raised.exception.code, "E-BUDGET-CATEGORY")

        # Sharing multiplier < 1 and unknown category
        with self.assertRaises(budget.BseError) as raised:
            budget.share_item(self.repo, "Health", "Visits", 0.5)
        self.assertEqual(raised.exception.code, "E-BUDGET-AMOUNT")
        with self.assertRaises(budget.BseError) as raised:
            budget.share_category(self.repo, "Health", 0)
        self.assertEqual(raised.exception.code, "E-BUDGET-AMOUNT")
        with self.assertRaises(budget.BseError) as raised:
            budget.share_category(self.repo, "Missing", 2)
        self.assertEqual(raised.exception.code, "E-BUDGET-CATEGORY")

    # Verifies blank/duplicate/subtree category errors, rename propagation, child reassignment and empty-tree summary refusal.
    def test_categories_and_summary_edge_cases(self):
        with self.assertRaises(budget.BseError):
            categories.add(self.repo, "   ")
        with self.assertRaises(budget.BseError):
            categories.rename(self.repo, "Utility", "Health")
        with self.assertRaises(budget.BseError):
            categories.delete(self.repo, "Health", move_to="Doctor")
        # Rename propagates across vendor_master, vendor_rule and share_exclusion
        self.repo._execute(
            "INSERT INTO vendor_master (sort_order,description,match_key,vendor_name,category) "
            "VALUES (0,'X','x','V','Health')"
        )
        self.repo._execute(
            "INSERT INTO vendor_rule (line_no,pattern,vendor_name,category) VALUES (0,'p','V','Health')"
        )
        self.repo._execute("INSERT INTO share_exclusion (category) VALUES ('Health')")
        categories.rename(self.repo, "Health", "Care")
        self.assertEqual(self.repo._execute("SELECT category FROM vendor_master")[0][0], "Care")
        self.assertEqual(self.repo._execute("SELECT category FROM vendor_rule")[0][0], "Care")
        self.assertEqual(self.repo._execute("SELECT category FROM share_exclusion")[0][0], "Care")
        # Delete moves children to target category
        categories.delete(self.repo, "Care", move_to="Utility")
        self.assertEqual("Utility", budget.rollup(self.repo)("Doctor"))

        # Empty category table -> summary refuses
        self.repo._execute("UPDATE category SET parent_id=NULL")
        self.repo._execute("DELETE FROM category")
        with self.assertRaises(budget.BseError):
            summary.rolling_summary(self.repo)


if __name__ == "__main__":
    unittest.main()
