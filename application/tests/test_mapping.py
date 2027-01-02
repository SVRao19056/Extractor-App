import shutil
import unittest
from datetime import datetime

import openpyxl
from helpers import Env

from bse import budget, intake, mapping
from bse.persistence import open_repository
from bse.report_workbook import create_report


def budget_workbook(path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Masters"
    ws.append(["Major Category", "Minor Category", "Parent Major Category", "Payment Frequency"])
    ws.append(["Health", "Health\nInsurance", "Health"])
    ws.append(["Grocery", "Food", "Grocery"])
    plan = wb.create_sheet("Plan A")
    plan.append(
        [
            "Item Description",
            "Major Category",
            "Minor Category",
            "Payment Frequency",
            "Amt\n per Freq (€)",
        ]
    )
    plan.append(["Food shop", "Grocery", "Food", "Monthly", 200])
    plan.append([])
    plan.append(["Major Category", "Monthly Total (€)", "Shared Budget"])
    plan.append(["Grocery", 200, 400])
    wb.save(path)
    return path


def manual_workbook(path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Conversion Ranges"
    ws.append(
        [
            "Transaction Name",
            "Vendor Name",
            "Category",
            "FallBack for vendor",
            "Fallback for Category ",
            "UnMatched items",
            "Ignore List",
        ]
    )
    ws.append(["COMPRA   LIDL", None, None, "LIDL", "Grocery", None, "Adjustments"])
    ws.append(["Sat Market", None, None, "Grocery", "Grocery"])
    period = wb.create_sheet("Dec 1 to Dec 2")
    period["A8"] = "DATA MOV."
    period["A9"] = datetime(2026, 12, 1)
    period["C10"] = "Adjustments"
    period["C11"], period["F11"] = "Sat Market", -5.0
    period["A12"] = "Totals"
    budget = wb.create_sheet("Budget Link")
    budget.append(["title"])
    budget.append(["Major Category", "Monthly"])
    budget.append(["Grocery", 200, 0, 0, 0, 0, 400])
    wb.create_sheet("Rolling Income Expenditure")
    wb.save(path)
    return path


class MappingTests(unittest.TestCase):
    def setUp(self):
        self.env = Env()
        self.addCleanup(self.env.cleanup)
        self.env.migrate()
        self.manual = manual_workbook(self.env.tmp / "manual.xlsx")
        self.repo = open_repository(self.env.settings().database)
        self.addCleanup(self.repo.close)
        mapping.seed_from_workbook(self.repo, self.manual)
        budget.import_workbook(self.repo, budget_workbook(self.env.tmp / "budget.xlsx"), "EUR")
        con_sql = self.repo._execute
        con_sql("PRAGMA foreign_keys = OFF")
        for row_no, (description, amount) in enumerate(
            [("COMPRA LIDL", -1000), ("COMPRA   NEW SHOP", -250), ("TR-IPS-Lucy", 9000)], start=1
        ):
            con_sql(
                "INSERT INTO statement_transaction (statement_id,row_no,movement_date,value_date,description,"
                "amount_minor,ledger_balance_minor,row_fingerprint) VALUES ('s',?,?,?,?,?,0,?)",
                (row_no, "2026-12-02", "2026-12-02", description, amount, str(row_no)),
            )

    def report(self, name):
        unmatched = self.env.tmp / f"{name}-unmatched.xlsx"
        output = create_report(
            self.env.db,
            self.manual,
            self.env.tmp / f"{name}.xlsx",
            "2026-12-01",
            "2026-12-02",
            unmatched,
        )
        return openpyxl.load_workbook(output), unmatched

    # Verifies vendor/category lookup resolves at report time, surfaces unmatched items and preserves ignore patterns.
    def test_vendor_and_category_are_resolved_not_stored(self):
        resolve = mapping.resolver(self.repo)
        self.assertEqual(("LIDL", "Grocery"), resolve("COMPRA LIDL"))
        self.assertEqual((None, None), resolve("COMPRA   NEW SHOP"))
        wb, unmatched = self.report("first")
        self.assertEqual(5, wb["Conversion Ranges"].max_column)
        self.assertEqual(
            ["adjustments"], [p.casefold() for p in mapping.ignore_patterns(self.repo)]
        )
        items = openpyxl.load_workbook(unmatched).active
        self.assertEqual("COMPRA   NEW SHOP", items["A2"].value)

    # Verifies applying corrected unmatched items via apply_corrections updates the master and clears unmatched output.
    def test_correction_updates_master_and_rerun_is_clean(self):
        _, unmatched = self.report("first")
        wb = openpyxl.load_workbook(unmatched)
        ws = wb.active
        for row, values in ((2, ("Shop", "Restaurant")), (3, ("Lucy Deposit", "Lucy Deposit"))):
            ws.cell(row, 2).value, ws.cell(row, 3).value = values
        folder = self.env.inbox / intake.UNMATCHED
        folder.mkdir()
        dropped = folder / "fixed.xlsx"
        wb.save(dropped)
        settings = self.env.settings()
        self.assertEqual(
            "processed",
            intake.handle(settings, dropped, intake.UNMATCHED, folder, environ=self.env.environ),
        )
        self.assertFalse(dropped.exists())
        report, again = self.report("second")
        conversion = report["Conversion Ranges"]
        self.assertFalse(again.exists())
        self.assertEqual(5, conversion.max_column)
        self.assertEqual(
            ["COMPRA   NEW SHOP", "Shop", "Restaurant", "Shop", "Restaurant"],
            [conversion.cell(5, c).value for c in range(1, 6)],
        )

    # Verifies period tab heading, adjustments inclusion, breakdown columns and Totals row calculations.
    def test_period_tab_and_category_breakdown(self):
        report, _ = self.report("first")
        ws = report["Dec 1 to Dec 2"]
        self.assertEqual("Expenses for the Period: 1 Dec 2026 to 2 Dec 2026", ws["A1"].value)
        self.assertEqual("Expenses in the period (Dec 1 to Dec 2)", ws["F4"].value)
        self.assertEqual(["Health", "Grocery", None], [ws.cell(3, c).value for c in range(7, 10)])
        self.assertEqual(15.0, ws["H4"].value)  # 10.00 statement + 5.00 adjustment
        self.assertEqual(
            [None] * 30, [ws.cell(r, c).value for r in (5, 6, 7) for c in range(6, 16)]
        )
        self.assertEqual("LIDL", ws["D9"].value)
        totals = next(r for r in range(9, 30) if ws.cell(r, 1).value == "Totals")
        self.assertEqual(17.5, ws.cell(totals, 9).value)
        self.assertEqual(15.0, ws.cell(totals, 12).value)  # Grocery column (L)
        self.assertEqual("Grocery", ws["L8"].value)
        self.assertIsNone(ws["M8"].value)

    # Verifies incoming credits appear in the income_deposited view and Income Deposited tab, not expense columns.
    def test_credits_are_a_view_and_not_category_columns(self):
        self.assertEqual(
            [("TR-IPS-Lucy", 9000)],
            self.repo._execute("SELECT description,amount_minor FROM income_deposited"),
        )
        wb = self.report("first")[0]
        self.assertEqual(90, wb["Income Deposited"]["D3"].value)

    # Verifies known minor categories roll up to their parent major category while unknown ones return None.
    def test_minor_category_rolls_up_and_unknown_does_not(self):
        major_of = budget.rollup(self.repo)
        self.assertEqual("Health", major_of("Health insurance"))
        self.assertIsNone(major_of("Unknown Group"))

    # Verifies keyword rules override the vendor master until deleted, when resolution falls back to the master.
    def test_keyword_rule_overrides_the_master(self):
        mapping.set_rule(self.repo, "lidl", "Lidl PT", "Restaurant")
        self.assertEqual(("Lidl PT", "Restaurant"), mapping.resolver(self.repo)("COMPRA LIDL"))
        conversion = self.report("first")[0]["Conversion Ranges"]
        self.assertEqual(
            ["Lidl PT", "Restaurant", "LIDL", "Grocery"],
            [conversion.cell(3, c).value for c in range(2, 6)],
        )
        mapping.delete_rule(self.repo, "LIDL")
        self.assertEqual(("LIDL", "Grocery"), mapping.resolver(self.repo)("COMPRA LIDL"))

    # Verifies a keyword rule matches a description not present in the master and removes it from unmatched items.
    def test_keyword_rule_matches_unknown_description(self):
        mapping.set_rule(self.repo, "new shop", "Shop", "Grocery")
        self.assertNotIn(
            "COMPRA   NEW SHOP", mapping.unmatched(self.repo, "2026-12-01", "2026-12-02")[1]
        )

    # Verifies formula-like text starting with '=' is written with string data_type to prevent formula injection.
    # Seeding from a workbook without the Ignore List column must not wipe the stored list.
    def test_seeding_a_report_keeps_the_ignore_list(self):
        wb = openpyxl.load_workbook(self.manual)
        wb["Conversion Ranges"].delete_cols(6, 3)
        trimmed = self.env.tmp / "trimmed.xlsx"
        wb.save(trimmed)
        mapping.seed_from_workbook(self.repo, trimmed)
        self.assertEqual(["Adjustments"], mapping.ignore_patterns(self.repo))

    def test_formula_like_description_is_written_as_text(self):
        wb = openpyxl.Workbook()
        mapping.set_text(wb.active["A1"], "=1+1")
        self.assertEqual("s", wb.active["A1"].data_type)

    # Verifies import_corrections rejects a workbook that is not in the unmatched-items format.
    def test_wrong_workbook_is_rejected(self):
        other = self.env.tmp / "other.xlsx"
        shutil.copy(self.manual, other)
        with self.assertRaises(mapping.BseError):
            mapping.import_corrections(self.repo, other)

    # Verifies missing/corrupt/no-tab workbooks, Rules tab seeding, rule update/delete errors and correction skip/update.
    def test_mapping_edge_cases(self):
        # Missing / corrupt workbook
        with self.assertRaises(mapping.BseError) as raised:
            mapping.seed_from_workbook(self.repo, self.env.tmp / "missing.xlsx")
        self.assertEqual(raised.exception.code, "E-FILE-FORMAT")
        corrupt = self.env.tmp / "corrupt.xlsx"
        corrupt.write_bytes(b"not-a-zip")
        with self.assertRaises(mapping.BseError) as raised:
            mapping.seed_from_workbook(self.repo, corrupt)
        self.assertEqual(raised.exception.code, "E-FILE-FORMAT")

        # Workbook missing Conversion Ranges tab
        no_tab = self.env.tmp / "notab.xlsx"
        openpyxl.Workbook().save(no_tab)
        with self.assertRaises(mapping.BseError) as raised:
            mapping.seed_from_workbook(self.repo, no_tab)
        self.assertEqual(raised.exception.code, "E-FILE-FORMAT")

        # Seed workbook with a Rules tab
        wb = openpyxl.load_workbook(self.manual)
        rules_ws = wb.create_sheet("Rules")
        rules_ws.append(["Keyword / Pattern", "Vendor", "Category"])
        rules_ws.append(["LIDL", "Lidl Store", "Grocery"])
        wb.save(self.manual)
        counts = mapping.seed_from_workbook(self.repo, self.manual)
        self.assertEqual(counts["rules"], 1)

        # set_rule missing fields and updating existing rule; delete_rule unknown keyword
        with self.assertRaises(mapping.BseError):
            mapping.set_rule(self.repo, "", "V", "C")
        mapping.set_rule(self.repo, "lidl", "Lidl Updated", "Food")
        self.assertEqual(mapping.rules(self.repo), [("LIDL", "Lidl Updated", "Food")])
        with self.assertRaises(mapping.BseError):
            mapping.delete_rule(self.repo, "nonexistent")

        # import_corrections skips blank and incomplete rows and updates existing master row
        corr = self.env.tmp / "corr.xlsx"
        cwb = openpyxl.Workbook()
        cws = cwb.active
        cws.title = mapping.UNMATCHED_FOLDER
        cws.append(list(mapping.UNMATCHED_HEADERS))
        cws.append([None, "V", "C"])  # blank name: ignored
        cws.append(["INCOMPLETE", "V", None])  # missing category: skipped
        cws.append(["COMPRA   LIDL", "L2", "C2"])  # existing master row: updated
        cwb.save(corr)
        result = mapping.import_corrections(self.repo, corr)
        self.assertEqual(result, {"updated": 1, "skipped": 1})
        self.assertEqual(mapping.lookup(self.repo)["compra lidl"], ("L2", "C2"))


if __name__ == "__main__":
    unittest.main()
