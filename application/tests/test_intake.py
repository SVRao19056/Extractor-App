import contextlib
import dataclasses
import io
import re
import unittest
import zipfile
from pathlib import Path

import openpyxl
from helpers import Env

from bse import budget_updates, history, intake
from bse.errors import BseError
from bse.persistence import open_repository
from bse.report_workbook import _require_one_currency
from bse.settings import _bank_sources, for_bank


class BankSourceTests(unittest.TestCase):
    """Region, currency and layout can differ from bank to bank."""

    BLOCK = {"region": "PT", "currency": "USD", "profile": "p"}

    def setUp(self):
        self.env = Env()
        self.addCleanup(self.env.cleanup)

    # A bank with its own table uses it; other banks use [source].
    def test_bank_table_overrides_the_default(self):
        sources = _bank_sources({"B": dict(self.BLOCK)}, ["A", "B"])
        settings = dataclasses.replace(self.env.settings(), banks=("A", "B"), bank_sources=sources)
        self.assertEqual("USD", for_bank(settings, "B").source["currency"])
        self.assertEqual(settings.source, for_bank(settings, "A").source)

    # Unlisted banks, unknown keys and missing values are refused.
    def test_invalid_bank_tables_are_refused(self):
        for tables in (
            {"C": self.BLOCK},
            {"A": dict(self.BLOCK, extra=1)},
            {"A": {"region": "PT"}},
        ):
            with self.assertRaises(BseError):
                _bank_sources(tables, ["A"])

    # A report never adds amounts in different currencies together.
    def test_mixed_currencies_are_refused(self):
        class Repo:
            def __init__(self, rows):
                self.rows = rows

            def _execute(self, sql, params=()):
                return [(1,)] if "sqlite_master" in sql else self.rows

        _require_one_currency(Repo([("EUR",)]))
        with self.assertRaises(BseError):
            _require_one_currency(Repo([("EUR",), ("USD",)]))


class UpdateFolderTests(unittest.TestCase):
    def setUp(self):
        self.env = Env()
        self.addCleanup(self.env.cleanup)
        self.env.migrate()
        self.settings = self.env.settings()
        intake.prepare(self.env.inbox)
        self.folder = self.env.inbox / intake.BUDGET
        self.repo = open_repository(self.settings.database)
        self.addCleanup(self.repo.close)
        self.repo._execute("INSERT INTO category (name,name_key) VALUES ('Grocery','grocery')")

    def workbook(self, name, *rows):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = budget_updates.SHEET
        ws.append(budget_updates.HEADERS)
        for row in rows:
            ws.append(row)
        path = self.folder / name
        wb.save(path)
        return path

    def handle(self, path):
        with contextlib.redirect_stdout(io.StringIO()):
            return intake.handle(
                self.settings, path, intake.BUDGET, self.folder, environ=self.env.environ
            )

    def amounts(self):
        return self.repo._execute("SELECT description,amount_per_frequency_minor FROM budget_item")

    ADD = ("add", "item", None, "Food", "Grocery", "Grocery", "Monthly", 100)

    # Both update folders get the three status folders.
    def test_folders_are_created(self):
        for kind in intake.KINDS:
            for state in intake.STATES:
                self.assertTrue((self.env.inbox / kind / state).is_dir())

    # Add, change and delete are applied, filed under processed, backed up and versioned.
    def test_budget_changes_are_applied_and_recorded(self):
        self.assertEqual(
            "processed",
            self.handle(
                self.workbook(
                    "a.xlsx", self.ADD, ("add", "income", None, "Pay", None, None, None, 900)
                )
            ),
        )
        self.assertEqual(
            "processed",
            self.handle(
                self.workbook(
                    "b.xlsx", ("change", "item", None, "Food", "Grocery", "Grocery", None, 150)
                )
            ),
        )
        self.assertEqual([("Food", 15000)], self.amounts())
        self.assertEqual(
            "processed",
            self.handle(
                self.workbook("c.xlsx", ("delete", "item", None, "Food", "Grocery", "Grocery"))
            ),
        )
        self.assertEqual([], self.amounts())
        self.assertGreaterEqual(len(history.versions(self.repo)), 3)
        self.assertEqual(3, len(list((self.folder / "processed").glob("*.xlsx"))))
        self.assertTrue(list((self.env.db.parent / "backups").glob("*-update.sqlite3")))

    # One bad row changes nothing; the note names the row but no values.
    def test_bad_row_rejects_the_whole_file(self):
        path = self.workbook(
            "a.xlsx", self.ADD, ("add", "item", None, "Secret", "Nowhere", "Grocery", "Monthly", 1)
        )
        self.assertEqual("errors", self.handle(path))
        self.assertEqual([], self.amounts())
        note = next((self.folder / "errors").glob("*.txt")).read_text(encoding="utf-8")
        self.assertIn("row 3", note)
        self.assertNotIn("Secret", note)

    # Dropping an already applied file again is refused.
    def test_same_file_is_not_applied_twice(self):
        path = self.workbook("a.xlsx", self.ADD)
        data = path.read_bytes()
        self.handle(path)
        path.write_bytes(data)
        self.assertEqual("errors", self.handle(path))

    # Files that are not safe to open go to quarantine and are never parsed.
    def test_unsafe_files_are_quarantined(self):
        text = self.folder / "a.xlsx"
        text.write_text("not a workbook")
        macro = self.folder / "b.xlsx"
        with zipfile.ZipFile(macro, "w") as archive:
            archive.writestr("xl/vbaProject.bin", b"x")
        self.assertEqual(["quarantine", "quarantine"], [self.handle(text), self.handle(macro)])
        self.assertEqual(2, len(list((self.folder / "quarantine").glob("*.xlsx"))))

    # The template lists current values and can be filled in and applied.
    def test_template_round_trip(self):
        self.handle(self.workbook("a.xlsx", self.ADD))
        path = budget_updates.write_template(self.repo, self.env.tmp / "t.xlsx")
        wb = openpyxl.load_workbook(path)
        ws = wb[budget_updates.SHEET]
        ws["A2"], ws["H2"] = "change", 175
        wb.save(path)
        self.assertEqual(
            {"add": 0, "change": 1, "delete": 0},
            budget_updates.apply_workbook(self.repo, path, "EUR"),
        )
        self.assertEqual([("Food", 17500)], self.amounts())


class DocumentationLinkTests(unittest.TestCase):
    # The home page and the manual link only to files and headings that exist.
    def test_manual_links_resolve(self):
        root = Path(__file__).resolve().parents[2]
        for name in (
            "README.md",
            "docs/user_manual/user_manual_home.md",
            "docs/user_manual/user-manual.md",
            "docs/user_manual/user-settings-recommendations.md",
        ):
            text = (root / name).read_text(encoding="utf-8")
            for target, anchor in re.findall(
                r"\]\((docs/user_manual/user-manual\.md|)#([a-z-]+)\)", text
            ):
                page = (root / (target or name)).read_text(encoding="utf-8")
                headings = [
                    h.strip().lower().replace(" ", "-")
                    for h in re.findall(r"^#+ (.+)$", page, re.M)
                ]
                self.assertIn(anchor, headings, f"{name}: #{anchor}")
        self.assertIn("## Usage Instructions", (root / "README.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
