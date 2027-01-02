"""The real commands, run as separate processes in a throw-away home folder. Synthetic data only."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import openpyxl

APP = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(APP / "src"), str(APP / "tests")]

from helpers import Env  # noqa: E402
from test_budget import workbook as budget_workbook  # noqa: E402
from test_mapping import manual_workbook  # noqa: E402

RUNNER = APP.parent / "scripts" / "bse_local.py"


class CliWorkflowTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        config = self.home / ".config" / "bse"
        config.mkdir(parents=True)
        for example, name in (
            ("user_settings.yaml.example", "user_settings.yaml"),
            ("pii_rules.user.yaml.example", "pii_rules.user.yaml"),
        ):
            shutil.copy(APP / "user" / example, config / name)
            (config / name).chmod(0o600)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("BSE_")}
        self.env.update(HOME=str(self.home), USERPROFILE=str(self.home), PYTHONIOENCODING="utf-8")
        self.budget = budget_workbook(self.home / "budget.xlsx")
        self.manual = manual_workbook(self.home / "manual.xlsx")

    def run_bse(self, *args, expect=0) -> str:
        done = subprocess.run(
            [sys.executable, str(RUNNER), *map(str, args)],
            check=False,
            env=self.env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=120,
            stdin=subprocess.DEVNULL,
        )
        self.assertEqual(expect, done.returncode, f"{args}\n{done.stdout}\n{done.stderr}")
        return done.stdout + done.stderr

    def prepare(self):
        self.run_bse("keys", "init", "--env", "dev")
        self.run_bse("db", "migrate")
        self.run_bse("budget", "import", self.budget)
        self.run_bse("mapping", "seed", self.manual)

    def load_statement(self):
        fixture = Env()
        self.addCleanup(fixture.cleanup)
        fixture.workbook("statement.xlsx")
        inbox = self.home / "bse" / "inbox"
        inbox.mkdir(parents=True, exist_ok=True)
        shutil.copy(fixture.inbox / "statement.xlsx", inbox / "statement.xlsx")
        # A statement for an account nobody registered is rejected; registering it is a deliberate step.
        shutil.copy(inbox / "statement.xlsx", inbox / "copy.xlsx")
        self.assertIn("E-BANK-UNKNOWN", self.run_bse("extract", "copy.xlsx", expect=3))
        self.run_bse("bank", "enrol", "statement.xlsx")
        self.assertIn("registered", self.run_bse("bank", "list"))
        self.run_bse("extract", "statement.xlsx")

    def generate(self):
        output = self.run_bse("report", "generate", "--template", self.manual)
        line = next(x for x in output.splitlines() if x.startswith("report generated: "))
        return openpyxl.load_workbook(line.split(": ", 1)[1]), output

    # Verifies 'report generate' refuses to run (exit 3) before any bank statement has been extracted.
    def test_report_is_refused_before_a_statement_is_loaded(self):
        self.prepare()
        self.assertIn(
            "no bank transactions",
            self.run_bse("report", "generate", "--template", self.manual, expect=3),
        )

    # Verifies extract -> report generate -> fill unmatched items -> mapping import -> clean re-generation.
    def test_extract_report_correct_and_rerun(self):
        self.prepare()
        self.load_statement()
        report, output = self.generate()
        self.assertIn("transactions: 10", output)
        self.assertRegex(output, r"verification: \d+ checks passed")
        line = next(x for x in output.splitlines() if x.startswith("unmatched items: "))
        unmatched = Path(line.split(": ", 1)[1])
        book = openpyxl.load_workbook(unmatched)
        rows = book.active.max_row
        for row in range(2, rows + 1):
            book.active.cell(row, 2).value, book.active.cell(row, 3).value = "Shop", "Power"
        book.save(unmatched)
        self.run_bse("mapping", "import", unmatched)
        report, output = self.generate()
        self.assertNotIn("unmatched items:", output)
        self.assertEqual(5, report["Conversion Ranges"].max_column)

    # Verifies 'report verify --all-transactions' passes on a good report and catches a tampered total (exit 1).
    def test_report_totals_reconcile_and_a_wrong_total_is_caught(self):
        self.prepare()
        self.load_statement()
        self.run_bse("category", "add", "Travel")
        self.run_bse("rule", "set", "a", "--merchant", "Shop", "--category", "Travel")
        output = self.run_bse(
            "report",
            "generate",
            "--template",
            self.manual,
            "--from",
            "2000-01-01",
            "--to",
            "2099-12-31",
        )
        path = Path(
            next(x for x in output.splitlines() if x.startswith("report generated: ")).split(
                ": ", 1
            )[1]
        )
        checked = self.run_bse("report", "verify", path, "--all-transactions")
        self.assertIn("all checks passed", checked)
        self.assertNotIn("SKIP", checked)

        book = openpyxl.load_workbook(path)
        period = next(ws for ws in book.worksheets if ws["A8"].value == "DATA MOV.")
        period["G4"] = (period["G4"].value or 0) + 1
        book.save(path)
        failed = self.run_bse("report", "verify", path, expect=1)
        self.assertIn("FAIL  Expenses in the period (row 4)", failed)

    # Verifies category add/delete, keyword rule and item sharing CLI changes flow into the generated report.
    def test_budget_changes_are_versioned_and_a_dated_report_uses_them(self):
        self.prepare()
        self.load_statement()
        added = self.run_bse(
            "budget", "income", "add", "--description", "Salary", "--amount", "900"
        )
        self.assertIn("budget version: V", added)
        self.run_bse("budget", "item", "change", "1", "--amount", "500")
        listed = self.run_bse("budget", "version", "list")
        version = listed.strip().splitlines()[-1].split()[0]
        self.assertIn("500.00", self.run_bse("budget", "version", "show", version))
        output = self.run_bse(
            "report",
            "generate",
            "--template",
            self.manual,
            "--from",
            "2026-01-01",
            "--to",
            "2099-12-31",
        )
        path = next(x for x in output.splitlines() if x.startswith("report generated: ")).split(
            ": ", 1
        )[1]
        self.assertIn("Budget History", openpyxl.load_workbook(path).sheetnames)

    # A statement filed in its bank's folder is loaded as that bank's, without a prompt or --bank.
    def test_statement_in_a_bank_folder(self):
        self.prepare()
        fixture = Env()
        self.addCleanup(fixture.cleanup)
        fixture.workbook("statement.xlsx")
        folder = self.home / "bse" / "inbox" / "My Bank"
        folder.mkdir(parents=True)
        shutil.copy(fixture.inbox / "statement.xlsx", folder / "statement.xlsx")
        self.run_bse("bank", "enrol", "My Bank/statement.xlsx")
        self.assertIn("status=COMPLETED", self.run_bse("extract", "My Bank/statement.xlsx"))

    # The budget template can be written, filled in and applied, and the change is versioned.
    def test_budget_update_spreadsheet(self):
        self.prepare()
        path = self.home / "changes.xlsx"
        self.run_bse("budget", "template", path)
        book = openpyxl.load_workbook(path)
        sheet = book["Budget Updates"]
        sheet["A2"], sheet["H2"] = "change", 321
        book.save(path)
        self.assertIn("change=1", self.run_bse("budget", "apply", path))
        self.assertIn("budget-apply", self.run_bse("budget", "version", "list"))

    def test_category_rule_and_sharing_changes_reach_the_report(self):
        self.prepare()
        self.load_statement()
        self.run_bse("category", "add", "Travel")
        self.run_bse("rule", "set", "shop", "--merchant", "Shop", "--category", "Travel")
        self.run_bse("share", "item", "Health", "Visits", "--multiplier", "2")
        self.assertIn("x2", self.run_bse("share", "list"))
        report, _ = self.generate()
        headings = [c.value for c in report["Rolling Income Expenditure"][3] if c.value]
        self.assertEqual(["Utility", "Health", "Travel"], headings)
        self.run_bse("category", "delete", "Travel")
        report, _ = self.generate()
        self.assertNotIn("Travel", [c.value for c in report["Rolling Income Expenditure"][3]])

    # Verifies settings validate/show, dry-run and duplicate extract, audit verify, db backup and backfill-source CLI workflows.
    def test_settings_audit_duplicate_extract_backup_and_backfill(self):
        self.prepare()
        self.assertIn("settings OK", self.run_bse("settings", "validate"))
        self.assertIn('"region": "PT"', self.run_bse("settings", "show"))

        fixture = Env()
        self.addCleanup(fixture.cleanup)
        fixture.workbook("statement.xlsx")
        inbox = self.home / "bse" / "inbox"
        inbox.mkdir(parents=True, exist_ok=True)
        shutil.copy(fixture.inbox / "statement.xlsx", inbox / "statement.xlsx")

        self.run_bse("bank", "enrol", "statement.xlsx")
        self.assertIn("status=DRY_RUN", self.run_bse("extract", "statement.xlsx", "--dry-run"))
        self.assertIn(
            "no bank transactions",
            self.run_bse("report", "generate", "--template", self.manual, expect=3),
        )

        self.assertIn("status=COMPLETED", self.run_bse("extract", "statement.xlsx"))
        self.assertIn("status=DUPLICATE", self.run_bse("extract", "statement.xlsx"))
        self.assertIn("audit chain OK", self.run_bse("audit", "verify"))

        backup_out = self.run_bse("db", "backup")
        self.assertIn("database backup:", backup_out)
        backup_path = Path(backup_out.split("database backup: ", 1)[1].strip())
        self.assertTrue(backup_path.is_file())

        self.assertIn(
            "source set on 0 transactions",
            self.run_bse("db", "backfill-source", "--bank", "My Bank"),
        )

    # Verifies budget item/income CRUD, mapping exclude, category rename/move and sequential report placement CLI workflows.
    def test_budget_crud_exclude_category_tree_and_report_place(self):
        self.prepare()
        self.load_statement()
        self.assertIn("Utility", self.run_bse("budget", "categories", "list"))

        self.assertIn(
            "budget item added",
            self.run_bse(
                "budget",
                "item",
                "add",
                "--description",
                "Water",
                "--major",
                "Utility",
                "--minor",
                "Power",
                "--frequency",
                "Monthly",
                "--amount",
                "25.50",
            ),
        )
        items_out = self.run_bse("budget", "item", "list")
        self.assertIn("Water", items_out)
        water_id = next(line.split("\t")[0] for line in items_out.splitlines() if "Water" in line)
        self.assertIn(
            "budget item changed",
            self.run_bse("budget", "item", "change", water_id, "--amount", "30"),
        )
        self.assertIn("budget item deleted", self.run_bse("budget", "item", "delete", water_id))

        self.assertIn(
            "budget income added",
            self.run_bse("budget", "income", "add", "--description", "Bonus", "--amount", "100"),
        )
        income_out = self.run_bse("budget", "income", "list")
        self.assertIn("Bonus", income_out)
        bonus_id = next(line.split("\t")[0] for line in income_out.splitlines() if "Bonus" in line)
        self.assertIn(
            "budget income changed",
            self.run_bse("budget", "income", "change", bonus_id, "--description", "Award"),
        )
        self.assertIn("budget income deleted", self.run_bse("budget", "income", "delete", bonus_id))

        self.assertIn(
            "excluded from the shared total", self.run_bse("mapping", "exclude", "Utility")
        )
        self.run_bse("category", "add", "Leisure")
        self.run_bse("category", "rename", "Leisure", "--to", "Hobbies")
        self.run_bse("category", "move", "Hobbies", "--parent", "Health")
        self.assertIn("  Hobbies", self.run_bse("category", "list"))

        sample = self.home / "sample.xlsx"
        openpyxl.Workbook().save(sample)
        first = self.run_bse("report", "place", sample)
        second = self.run_bse("report", "place", sample)
        self.assertIn("report placed:", first)
        self.assertIn("report placed:", second)
        self.assertNotEqual(first.strip().splitlines()[-1], second.strip().splitlines()[-1])


if __name__ == "__main__":
    unittest.main()
