"""Bank onboarding in three regions, with made-up statements. No real bank layout or data is used."""

import dataclasses
import unittest
from pathlib import Path

import openpyxl
import yaml
from helpers import Env

from bse import mapping
from bse.bank import source_hash
from bse.context import build_context
from bse.errors import BseError
from bse.onboarding import onboard, settings_for_statement
from bse.parsing.money import parse_money
from bse.persistence import open_repository
from bse.pipeline import run_extract
from bse.privacy.checksums import aadhaar_ok, aba_ok
from bse.privacy.hasher import PiiHasher
from bse.privacy.rules import builtin_rules, region_rules
from bse.privacy.scanner import PiiScanner
from bse.report_scope import scoped_database
from bse.settings import load_keys

US = {"region": "US", "currency": "USD", "profile": "us_generic_v1", "overrides": {}}
IN = {"region": "IN", "currency": "INR", "profile": "in_generic_v1", "overrides": {}}


def statement(path: Path, currency: str, account: str, headings: list, rows: list) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Branch", "Currency"])
    ws.append(["Main", currency])
    ws.append(["Account Number", "Account Holder"])
    ws.append([account, "Test Person"])
    ws.append(["Period", "Balance"])
    ws.append(["2026-11-01 to 2026-11-30", rows[-1][-1]])
    ws.append([])
    ws.append([])
    ws.append(headings)
    for row in rows:
        ws.append(row)
    wb.save(path)


def us_statement(path):
    statement(
        path,
        "USD",
        "000111222",
        ["Date", "Value Date", "Description", "Amount", "Balance"],
        [
            ["11/03/2026", "11/03/2026", "GROCERY MART SSN 123-45-6789", "-1,234.50", "8,765.50"],
            ["11/04/2026", "11/04/2026", "PAYROLL", "2,000.00", "10,765.50"],
        ],
    )


def in_statement(path):
    statement(
        path,
        "INR",
        "9988776655",
        ["Date", "Value Date", "Description", "Withdrawal", "Deposit", "Balance"],
        [
            [
                "03/11/2026",
                "03/11/2026",
                "UPI/DR/1234/SHOP/pay@okbank",
                "1,23,456.78",
                "",
                "2,00,000.00",
            ],
            ["04/11/2026", "04/11/2026", "SALARY", "", "50,000.00", "2,50,000.00"],
        ],
    )


class OnboardingTests(unittest.TestCase):
    def setUp(self):
        self.env = Env()
        self.addCleanup(self.env.cleanup)
        self.env.migrate()
        self.env.workbook("pt.xlsx")
        us_statement(self.env.inbox / "us.xlsx")
        in_statement(self.env.inbox / "in.xlsx")
        base = self.env.settings()
        base.security.update(require_enrolled_account=True)
        self.settings = dataclasses.replace(
            base, banks=("Bank PT", "Bank US", "Bank IN"), bank_sources={}
        )
        self.context = self.env.context(self.settings)

    def extract(self, file, bank):
        return run_extract(
            self.settings,
            self.context,
            file,
            bank=bank,
            environ=self.env.environ,
            defer_file_routing=True,
        )

    def onboard(self, bank, details, file, label="main"):
        return onboard(self.settings, bank, details, file, label=label, environ=self.env.environ)

    # One statement from each of three banks in three regions is imported, each with its own currency.
    def test_a_statement_from_each_bank_is_imported(self):
        pt = dict(self.settings.source, overrides={})
        for bank, details, file in (
            ("Bank PT", pt, "pt.xlsx"),
            ("Bank US", US, "us.xlsx"),
            ("Bank IN", IN, "in.xlsx"),
        ):
            self.assertEqual("DRY_RUN", self.onboard(bank, details, file).status, bank)
            self.assertEqual("COMPLETED", self.extract(file, bank).status, bank)
        rows = self.env.sql(
            "SELECT s.currency_code,COUNT(*),COUNT(DISTINCT t.source) FROM statement_transaction t "
            "JOIN statement s ON s.statement_id=t.statement_id GROUP BY s.currency_code"
        )
        self.assertEqual({"EUR", "USD", "INR"}, {r[0] for r in rows})
        amounts = [
            r[0]
            for r in self.env.sql(
                "SELECT amount_minor FROM statement_transaction WHERE amount_minor IN (-12345678,5000000,-123450)"
            )
        ]
        self.assertEqual({-12345678, 5000000, -123450}, set(amounts))

    # Personal data is masked by the bank's own region rules.
    def test_region_rules_mask_personal_data(self):
        self.onboard("Bank US", US, "us.xlsx")
        self.onboard("Bank IN", IN, "in.xlsx")
        self.extract("us.xlsx", "Bank US")
        self.extract("in.xlsx", "Bank IN")
        text = " ".join(r[0] for r in self.env.sql("SELECT description FROM statement_transaction"))
        self.assertNotIn("123-45-6789", text)
        self.assertNotIn("pay@okbank", text)

    # A wrong layout registers nothing; an unregistered bank's account is refused.
    def test_wrong_layout_registers_nothing(self):
        self.assertEqual("REJECTED", self.onboard("Bank IN", IN, "us.xlsx").status)
        self.assertEqual([(0,)], self.env.sql("SELECT COUNT(*) FROM bank_account_profile"))
        self.assertEqual("E-BANK-UNKNOWN", self.extract("pt.xlsx", "Bank PT").code)

    # The settings file may not contradict the registration.
    def test_settings_file_and_registration_must_agree(self):
        self.onboard("Bank US", US, "us.xlsx")
        keys = self.env.environ
        loaded = load_keys(keys)
        source = source_hash(PiiHasher(loaded.hmac_key, loaded.hmac_key_id), "Bank US")
        conflicting = dataclasses.replace(self.settings, bank_sources={"Bank US": IN})
        with self.assertRaises(BseError):
            settings_for_statement(
                conflicting,
                "Bank US",
                source,
                "us.xlsx",
                PiiHasher(loaded.hmac_key, loaded.hmac_key_id),
                environ=keys,
            )

    # Each bank has its own vendor and category mapping, and one bank's report excludes the others.
    def test_mapping_and_report_scope_are_per_bank(self):
        self.onboard("Bank US", US, "us.xlsx")
        self.onboard("Bank IN", IN, "in.xlsx")
        self.extract("us.xlsx", "Bank US")
        self.extract("in.xlsx", "Bank IN")
        repo = open_repository(self.settings.database)
        self.addCleanup(repo.close)
        (source,) = repo._execute(
            "SELECT source FROM statement_transaction WHERE description='PAYROLL'"
        )[0]
        mapping.set_bank_mapping(repo, source, "PAYROLL", "Employer", "Income")
        resolve = mapping.resolver(repo)
        self.assertEqual(("Employer", "Income"), resolve("PAYROLL", source))
        self.assertEqual((None, None), resolve("PAYROLL", "another bank"))
        with scoped_database(self.env.db, "EUR", source) as (path, left_out, currency):
            self.assertEqual((2, "USD"), (left_out, currency))
            self.assertNotEqual(self.env.db, path)


class AccountProfileTests(unittest.TestCase):
    """One bank with two accounts in different currencies."""

    EUR_ACCOUNT, USD_ACCOUNT = "000111222", "333444555"

    def setUp(self):
        self.env = Env()
        self.addCleanup(self.env.cleanup)
        self.env.migrate()
        rows = [["11/03/2026", "11/03/2026", "SHOP", "-10.00", "90.00"]]
        headings = ["Date", "Value Date", "Description", "Amount", "Balance"]
        statement(self.env.inbox / "usd.xlsx", "USD", self.USD_ACCOUNT, headings, rows)
        statement(self.env.inbox / "eur.xlsx", "EUR", self.EUR_ACCOUNT, headings, rows)
        base = self.env.settings()
        base.security.update(require_enrolled_account=True)
        self.settings = dataclasses.replace(base, banks=("Bank US",), bank_sources={})
        self.context = self.env.context(self.settings)
        eur = dict(US, currency="EUR", profile="us_eur_v1")
        profile = yaml.safe_load(
            (self.env.cfg / "profiles" / "us_generic_v1.yaml").read_text(encoding="utf-8")
        )
        profile["profile"].update(id="us_eur_v1", supported_currencies=["EUR"])
        (self.env.cfg / "profiles" / "us_eur_v1.yaml").write_text(
            yaml.safe_dump(profile, sort_keys=False), encoding="utf-8"
        )
        for label, details, file in (("dollars", US, "usd.xlsx"), ("euros", eur, "eur.xlsx")):
            result = onboard(
                self.settings, "Bank US", details, file, label=label, environ=self.env.environ
            )
            self.assertEqual("DRY_RUN", result.status, f"{label} {result.code} {result.warnings}")

    def extract(self, file):
        return run_extract(
            self.settings,
            self.context,
            file,
            bank="Bank US",
            environ=self.env.environ,
            defer_file_routing=True,
        )

    # Each account's statement is read with its own currency, found by its account number.
    def test_each_account_has_its_own_currency(self):
        self.assertEqual("COMPLETED", self.extract("usd.xlsx").status)
        self.assertEqual("COMPLETED", self.extract("eur.xlsx").status)
        self.assertEqual(
            {("USD",), ("EUR",)}, set(self.env.sql("SELECT currency_code FROM statement"))
        )

    # A statement in an account's folder loads; another account's statement there is refused.
    def test_account_folder_must_match(self):
        folder = self.env.inbox / "Bank US" / "dollars"
        self.assertTrue(folder.is_dir())
        (self.env.inbox / "eur.xlsx").rename(folder / "wrong.xlsx")
        self.assertIn(
            self.extract("Bank US/dollars/wrong.xlsx").code,
            ("E-BANK-MISMATCH", "E-CURRENCY-MISMATCH"),
        )
        (self.env.inbox / "usd.xlsx").rename(folder / "right.xlsx")
        self.assertEqual("COMPLETED", self.extract("Bank US/dollars/right.xlsx").status)

    # Two accounts cannot share a label.
    def test_labels_are_unique_within_a_bank(self):
        statement(
            self.env.inbox / "third.xlsx",
            "USD",
            "777888999",
            ["Date", "Value Date", "Description", "Amount", "Balance"],
            [["11/03/2026", "11/03/2026", "X", "-1.00", "1.00"]],
        )
        with self.assertRaises(BseError):
            onboard(
                self.settings,
                "Bank US",
                US,
                "third.xlsx",
                label="dollars",
                environ=self.env.environ,
            )


class RegionDataTests(unittest.TestCase):
    # Indian digit grouping and check digits behave as published.
    def test_grouping_and_check_digits(self):
        env = Env()
        self.addCleanup(env.cleanup)
        settings = env.settings()
        locale = build_context(dataclasses.replace(settings, source=IN)).locale
        self.assertEqual(1234567800, parse_money("1,23,45,678.00", 2, locale))
        with self.assertRaises(BseError):
            parse_money("12,345,678.00", 2, locale)
        self.assertTrue(aba_ok("021000021"))
        self.assertFalse(aba_ok("021000022"))
        self.assertTrue(aadhaar_ok("234123412346"))
        self.assertFalse(aadhaar_ok("234123412345"))
        for details, text in (
            (US, "Route 021000021 call (415) 555-0132"),
            (IN, "PAN ABCPE1234F ph 9876543210"),
        ):
            pack = build_context(dataclasses.replace(settings, source=details)).region_pack
            scanner = PiiScanner(
                builtin_rules() + region_rules(pack.rules),
                PiiHasher(b"k" * 32, "k", 12),
                "redact",
                3,
            )
            self.assertEqual(2, scanner.scan(text).text.count("[PII:"), text)


if __name__ == "__main__":
    unittest.main()
