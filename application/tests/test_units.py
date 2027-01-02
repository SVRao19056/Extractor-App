import io
import os
import runpy
import subprocess
import sys
import tempfile
import unittest
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.dirname(__file__))

import base64
import hashlib
import hmac

import test_budget
from helpers import HOLDER, PROJECT, Env, key

from bse import bank, cli
from bse.context import LocaleRules
from bse.errors import BseError
from bse.parsing.dates import parse_date, parse_local_datetime, parse_period
from bse.parsing.money import parse_money
from bse.privacy import checksums
from bse.privacy.hasher import PiiHasher
from bse.privacy.rules import (
    PRIORITY,
    RegexRule,
    WordListRule,
    _probe_regexes,
    builtin_rules,
    fold,
    region_rules,
    user_rules,
)
from bse.privacy.scanner import PiiScanner
from bse.settings import read_config

EXIT_FILE_ERROR = 3

PT = LocaleRules(
    "pt-PT",
    ",",
    (".", " ", "\u00a0", "\u202f"),
    ("leading_minus",),
    ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"),
    True,
    "Europe/Lisbon",
)
US = LocaleRules(
    "en-US", ".", (",",), ("leading_minus", "parentheses"), ("%Y-%m-%d",), False, "UTC"
)


def code(fn, *a, **kw):
    try:
        fn(*a, **kw)
    except BseError as e:
        return e.code
    return None


class MoneyTests(unittest.TestCase):  # T-03, AC-03, AC-09
    # Verifies Portuguese decimal/thousands formats parse into exact integer minor units.
    def test_portuguese_table(self):
        for text, minor in [
            ("-8,99", -899),
            ("660,04", 66004),
            ("1.234,50", 123450),
            ("1 234,50", 123450),
            ("1\u00a0234,50", 123450),
            ("0,00", 0),
            ("12", 1200),
            ("-1.234.567,89", -123456789),
            ("5,5", 550),
        ]:
            self.assertEqual(parse_money(text, 2, PT), minor, text)

    # Verifies wrong separators, excess decimals, invalid grouping, blank, non-ASCII digits and optional None handling.
    def test_rejections(self):
        self.assertEqual(code(parse_money, "1,234.50", 2, PT), "E-PARSE-MONEY")
        self.assertEqual(code(parse_money, "12,345", 2, PT), "E-PARSE-PRECISION")
        self.assertEqual(code(parse_money, "1.23", 2, PT), "E-PARSE-MONEY")  # not a valid grouping
        self.assertEqual(
            code(parse_money, "1.234 567,00", 2, PT), "E-PARSE-MONEY"
        )  # mixed separators
        self.assertEqual(code(parse_money, "", 2, PT), "E-PARSE-MONEY")
        self.assertEqual(code(parse_money, "abc", 2, PT), "E-PARSE-MONEY")
        self.assertEqual(
            code(parse_money, "\u0661\u0662\u0663,00", 2, PT), "E-PARSE-MONEY"
        )  # non-ASCII digits
        self.assertIsNone(parse_money(None, 2, PT, optional=True))

    # Verifies parse_money error messages include field/row context without echoing the raw secret cell value.
    def test_error_message_never_echoes_value(self):
        try:
            parse_money("SECRET-VALUE 9", 2, PT, field="amount", row=12)
        except BseError as e:
            self.assertNotIn("SECRET", str(e))
            self.assertIn("amount row 12", str(e))

    # Verifies US locale formatting, parentheses negatives and zero-exponent currencies (e.g. JPY).
    def test_other_locale_and_currency_exponent(self):
        self.assertEqual(parse_money("1,234.50", 2, US), 123450)
        self.assertEqual(parse_money("(8.99)", 2, US), -899)
        self.assertEqual(code(parse_money, "1.234,50", 2, US), "E-PARSE-MONEY")
        self.assertEqual(parse_money("1,234", 0, US), 1234)  # JPY has no minor unit
        self.assertEqual(code(parse_money, "1,234.5", 0, US), "E-PARSE-PRECISION")

    # Verifies int, Decimal, float, bool/list rejection, trailing minus and leading plus money inputs.
    def test_numeric_cells(self):
        self.assertEqual(parse_money(12, 2, PT), 1200)
        self.assertEqual(parse_money(Decimal("1.50"), 2, PT), 150)
        self.assertEqual(parse_money(8.99, 2, PT), 899)
        self.assertEqual(code(parse_money, 8.995, 2, PT), "E-PARSE-PRECISION")
        self.assertEqual(code(parse_money, True, 2, PT), "E-PARSE-MONEY")
        self.assertEqual(code(parse_money, ["bad"], 2, PT), "E-PARSE-MONEY")
        trailing = LocaleRules(
            "en-US", ".", (",",), ("trailing_minus",), ("%Y-%m-%d",), False, "UTC"
        )
        self.assertEqual(parse_money("12.34-", 2, trailing), -1234)
        self.assertEqual(parse_money("+12.34", 2, trailing), 1234)


class DateTests(unittest.TestCase):
    # Verifies parse_date handles locale strings and midnight datetimes while rejecting non-zero times and bad dates.
    def test_dates(self):
        self.assertEqual(parse_date("2026-11-15", PT), date(2026, 11, 15))
        self.assertEqual(parse_date("15-11-2026", PT), date(2026, 11, 15))
        self.assertEqual(parse_date(datetime(2026, 11, 15), PT), date(2026, 11, 15))
        self.assertEqual(code(parse_date, datetime(2026, 11, 15, 8, 0), PT), "E-PARSE-DATE-TIME")
        self.assertEqual(code(parse_date, "15.11.2026", PT), "E-PARSE-DATE")
        self.assertEqual(code(parse_date, "2026-13-01", PT), "E-PARSE-DATE")

    # Verifies parse_date passthrough/type errors, parse_local_datetime parsing/errors and parse_period validation.
    def test_period(self):
        rx = r"De\s+(\d{4}-\d{2}-\d{2})\s+a\s+(\d{4}-\d{2}-\d{2})"
        self.assertEqual(parse_date(date(2026, 11, 15), PT), date(2026, 11, 15))
        self.assertEqual(code(parse_date, 12345, PT), "E-PARSE-DATE")
        self.assertEqual(parse_local_datetime("2026-11-15 11:30:00", PT), "2026-11-15 11:30:00")
        self.assertEqual(parse_local_datetime("15/11/2026 09:05", PT), "2026-11-15 09:05:00")
        self.assertEqual(code(parse_local_datetime, 12345, PT), "E-PARSE-DATE")
        self.assertEqual(code(parse_local_datetime, "not-a-datetime", PT), "E-PARSE-DATE")
        self.assertEqual(
            parse_period("De 2026-11-15 a 2026-11-24", rx, PT),
            (date(2026, 11, 15), date(2026, 11, 24)),
        )
        self.assertEqual(code(parse_period, "De 2026-11-24 a 2026-11-15", rx, PT), "E-PARSE-DATE")
        self.assertEqual(code(parse_period, "nothing", rx, PT), "E-PARSE-DATE")
        self.assertEqual(code(parse_period, None, rx, PT), "E-PARSE-DATE")


class ChecksumTests(unittest.TestCase):  # public example numbers
    # Verifies NIF, NIB, IBAN and Luhn checksum validators plus PiiHasher.equal constant-time comparison.
    def test_known_values(self):
        self.assertTrue(checksums.nif_ok("999999990"))
        self.assertFalse(checksums.nif_ok("999999991"))
        self.assertFalse(checksums.nif_ok("1234"))
        self.assertTrue(checksums.nif_ok("123456789"))
        self.assertTrue(checksums.nib_ok("000201231234567890154"))
        self.assertFalse(checksums.nib_ok("000201231234567890155"))
        self.assertFalse(checksums.nib_ok("123"))
        self.assertTrue(checksums.iban_ok("PT50000201231234567890154"))
        self.assertTrue(checksums.iban_ok("PT50 0002 0123 1234 5678 9015 4"))
        self.assertFalse(checksums.iban_ok("PT51000201231234567890154"))
        self.assertFalse(checksums.iban_ok("BAD"))
        self.assertTrue(checksums.luhn_ok("4111111111111111"))
        self.assertFalse(checksums.luhn_ok("4111111111111112"))
        self.assertFalse(checksums.luhn_ok("123"))
        self.assertTrue(PiiHasher.equal("abc", "abc"))
        self.assertFalse(PiiHasher.equal("abc", "abd"))


class HasherTests(unittest.TestCase):  # T-02 groundwork, SEC-01
    def setUp(self):
        self.h = PiiHasher(base64.urlsafe_b64decode(key(1) + "="), "k1")

    # Verifies hash_field normalises whitespace/case/account separators and separates domains.
    def test_deterministic_normalised_and_domain_separated(self):
        a = self.h.hash_field("holder_name", "Maria  Teste Silva")
        self.assertEqual(a, self.h.hash_field("holder_name", " maria teste silva "))
        self.assertNotEqual(a, self.h.hash_field("account_number", "Maria Teste Silva"))
        self.assertEqual(len(a), 64)
        self.assertEqual(
            self.h.hash_field("account_number", "00112 233-445"),
            self.h.hash_field("account_number", "00112233445"),
        )

    # Verifies different keys yield different hashes and keys shorter than 32 bytes raise ValueError.
    def test_key_changes_hash_and_short_key_refused(self):
        other = PiiHasher(base64.urlsafe_b64decode(key(9) + "="), "k2")
        self.assertNotEqual(
            self.h.hash_field("holder_name", "x"), other.hash_field("holder_name", "x")
        )
        with self.assertRaises(ValueError):
            PiiHasher(b"short", "k")

    # Verifies PiiHasher.__repr__ does not leak raw key material.
    def test_repr_hides_key(self):
        self.assertNotIn("key=", repr(self.h).replace("key_id=", ""))

    # Verifies hash_field matches a hand-computed HMAC-SHA256 known vector.
    def test_hmac_known_vector(self):
        k = b"k" * 32
        h = PiiHasher(k, "kk")
        want = hmac.new(k, b"holder_name\x1fabc", hashlib.sha256).hexdigest()
        self.assertEqual(h.hash_field("holder_name", "ABC"), want)


class ScannerTests(unittest.TestCase):  # T-06, T-07, AC-06, AC-07
    def setUp(self):
        self.hasher = PiiHasher(base64.urlsafe_b64decode(key(1) + "="), "k1")
        pack = read_config(PROJECT / "regions" / "PT.yaml")
        self.rules = builtin_rules() + region_rules(pack["rule"])

    def scan(self, text, extra=(), action="redact", seeds=False):
        s = PiiScanner(list(self.rules) + list(extra), self.hasher, action, 4)
        if seeds:
            s.add_seed_name(HOLDER)
            s.add_seed_account("00112 233445")
        return s.scan(text)

    def cats(self, r):
        return sorted(f.category for f in r.findings)

    # Verifies built-in and PT region detectors classify NIF, IBAN, NIB, PAN, email, phone, postcode and trip IDs.
    def test_detectors(self):
        cases = {
            "PAGAMENTO NIF 123456789": ["TAX_ID"],
            "PAGAMENTO NIF 123456788": [
                "ACCOUNT_LIKE"
            ],  # fails check digit: weak flag only, not redacted
            "COMPRA BOLT.EU/O/123456788": [],  # merchant trip ID in URL path, not standalone PII
            "EMPRESA NIF 999999990": [
                "PHONE"
            ],  # company tax number looks like a mobile number: kept as PHONE (RISK-18)
            "TRF PT50000201231234567890154": ["BANK_ACCOUNT"],
            "TRF PT50 0002 0123 1234 5678 9015 4 EXTRA": ["BANK_ACCOUNT"],
            "NIB 000201231234567890154": ["BANK_ACCOUNT"],
            "CARTAO 4111 1111 1111 1111": ["CARD"],
            "CONTACTO joao.teste@example.pt": ["EMAIL"],
            "MBWAY 912345678": ["PHONE"],
            "MORADA 4800-123 GUIMARAES": ["ADDRESS_PART"],
            "COMPRA 1234 PADARIA": [],
            "UBER P49336930D": [],
        }
        for text, expected in cases.items():
            self.assertEqual(self.cats(self.scan(text)), expected, text)

    # Verifies PT-NIF accepts personal prefixes 1-3 with valid checksum and flags invalid checksums weakly.
    def test_pt_nif_rule_personal_prefixes_and_checksum(self):
        cases = {
            "NIF 100000002": ["TAX_ID"],  # valid checksum and personal prefix 1
            "NIF 200000004": ["TAX_ID"],  # valid checksum and personal prefix 2
            "NIF 300000006": ["TAX_ID"],  # valid checksum and personal prefix 3
            "NIF 123456788": ["ACCOUNT_LIKE"],  # invalid checksum
        }
        for text, expected in cases.items():
            self.assertEqual(self.cats(self.scan(text)), expected, text)

    # Verifies company NIF prefix 9 is not classified as personal TAX_ID.
    def test_pt_nif_rule_does_not_treat_non_personal_prefix_as_personal(self):
        r = self.scan("NIF 999999990")
        self.assertNotIn("TAX_ID", self.cats(r))

    # Verifies a valid personal NIF is redacted using rule PT-NIF with action 'redact'.
    def test_pt_nif_rule_redacts_valid_personal_nif(self):
        r = self.scan("PAGAMENTO NIF 100000002")
        self.assertNotIn("100000002", r.text)
        nif_findings = [f for f in r.findings if f.category == "TAX_ID"]
        self.assertEqual(len(nif_findings), 1)
        self.assertEqual(nif_findings[0].rule_id, "PT-NIF")
        self.assertEqual(nif_findings[0].action, "redact")

    # Verifies redaction replaces matched text with a typed token and Finding stores no original match text.
    def test_redaction_replaces_value_with_token_and_hides_original(self):
        r = self.scan("PAGAMENTO NIF 123456789 OK")
        self.assertNotIn("123456789", r.text)
        self.assertRegex(r.text, r"PAGAMENTO NIF \[PII:TAX_ID:[0-9a-f]{12}\] OK")
        for f in r.findings:
            self.assertFalse(
                hasattr(f, "text") or hasattr(f, "value")
            )  # findings never hold the match

    # Verifies identical PII produces identical tokens while weak matches remain unredacted in flag mode.
    def test_same_value_same_token_different_value_different_token(self):
        a = self.scan("NIF 123456789").text
        b = self.scan("OUTRO 123456789").text
        self.assertEqual(a.split("NIF ")[1], b.split("OUTRO ")[1])
        self.assertEqual(
            self.scan("NIF 123456788").text, "NIF 123456788"
        )  # weak match is flagged, not redacted

    # Verifies header-seeded holder name and account number redact whole-word, case/accent-folded occurrences.
    def test_header_seeds(self):
        r = self.scan("TRF. MARIA TESTE SILVA", seeds=True)
        self.assertNotIn("MARIA", r.text)
        self.assertEqual(r.findings[0].source, "header_seed")
        r2 = self.scan(
            "transferencia silva maria", seeds=True
        )  # parts, any order, accents and case folded
        self.assertNotIn("silva", r2.text)
        self.assertEqual(self.scan("SILVEIRA LDA", seeds=True).findings, [])  # whole words only
        r3 = self.scan("DEBITO 00112233445 CONTA", seeds=True)
        self.assertNotIn("00112233445", r3.text)

    # Verifies custom user word-list and regex rules apply without code changes.
    def test_user_word_and_regex_without_code_change(self):  # AC-07
        words = WordListRule(
            "USR-W", "PERSON_NAME", "user", "redact", PRIORITY["user_word"], ["JOÃO EXEMPLO"]
        )
        r = self.scan("TRF joao exemplo", extra=[words])
        self.assertEqual(self.cats(r), ["PERSON_NAME"])
        rx = RegexRule("USR-R", "CUSTOM", "user", "flag", PRIORITY["user_regex"], r"REF\s?\d{6,}")
        r = self.scan("PAG REF 123456 X", extra=[rx])
        self.assertEqual(r.findings[0].action, "flag")
        self.assertIn("REF 123456", r.text)  # flag only: text untouched

    # Verifies global flag-only action leaves text unchanged and emits no replacement token.
    def test_global_flag_only_changes_nothing_in_text(self):
        r = self.scan("NIF 123456789", action="flag")
        self.assertEqual(r.text, "NIF 123456789")
        self.assertEqual(r.findings[0].action, "flag")
        self.assertIsNone(r.findings[0].token)

    # Verifies overlapping matches resolve to the single longest span (IBAN beats NIB/digits/NIF).
    def test_longest_span_wins(self):
        r = self.scan("TRF PT50000201231234567890154")
        self.assertEqual(len(r.findings), 1)  # not also NIB, digits, NIF

    # Verifies Unicode folding preserves string length so span offsets stay aligned with original text.
    def test_fold_is_length_preserving(self):
        for s in ["ÇÃO İstanbul ß ªº", "MARIA", "Ǆ"]:
            self.assertEqual(len(fold(s)), len(s))

    # Verifies PT-TRANSFER-COUNTERPARTY is disabled by default and redacts counterparty names when enabled.
    def test_counterparty_rule_is_off_by_default_and_works_when_enabled(self):
        self.assertEqual(self.cats(self.scan("TRF. FULANO DE TAL")), [])
        pack = read_config(PROJECT / "regions" / "PT.yaml")["rule"]
        for r in pack:
            if r["id"] == "PT-TRANSFER-COUNTERPARTY":
                r["enabled"] = True
        rules = builtin_rules() + region_rules(pack)
        out = PiiScanner(rules, self.hasher).scan("TRF. FULANO DE TAL")
        self.assertTrue(out.text.startswith("TRF. [PII:PERSON_NAME:"))

    # Verifies empty input/word list, invalid region/user rules, >100 regex limit and regex timeout/slow probes.
    def test_rules_and_scanner_edge_cases(self):
        self.assertEqual(PiiScanner([], self.hasher).scan("").text, "")
        empty_wl = WordListRule(
            "USR-EMPTY", "CUSTOM", "user", "flag", PRIORITY["user_word"], ["  "]
        )
        self.assertEqual(empty_wl.find("hello", "hello"), [])
        self.assertEqual(user_rules(None), [])

        with self.assertRaises(BseError) as cm:
            region_rules([{"id": "R1", "category": "INVALID", "type": "regex", "pattern": "x"}])
        self.assertEqual(cm.exception.code, "E-PII-RULE-INVALID")
        with self.assertRaises(BseError) as cm:
            region_rules([{"id": "R1", "category": "CUSTOM", "type": "unknown"}])
        self.assertEqual(cm.exception.code, "E-PII-RULE-INVALID")

        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "rules.yaml")
            path = Path(p)
            for body, expected in (
                ("schema_version: 1\nextra: {x: 1}\n", "E-CFG-UNKNOWN-KEY"),
                (
                    "schema_version: 1\nregex:\n"
                    + "".join(f"  - {{id: USR-R{i}, pattern: a}}\n" for i in range(101)),
                    "E-PII-RULE-INVALID",
                ),
                ("schema_version: 1\nregex:\n  - {id: BAD, pattern: a}\n", "E-PII-RULE-INVALID"),
                (
                    "schema_version: 1\nregex:\n  - {id: USR-F, pattern: a, flags: [NOPE]}\n",
                    "E-PII-RULE-INVALID",
                ),
            ):
                path.write_text(body, encoding="utf-8")
                path.chmod(0o600)
                with self.assertRaises(BseError) as cm:
                    user_rules(path)
                self.assertEqual(cm.exception.code, expected)

        with patch(
            "bse.privacy.rules.subprocess.run",
            side_effect=subprocess.TimeoutExpired("py", 5, output=b""),
        ):
            with self.assertRaises(BseError) as cm:
                _probe_regexes([("USR-SLOW", "a", 0)])
            self.assertEqual(cm.exception.code, "E-PII-RULE-UNSAFE")

        with patch(
            "bse.privacy.rules.subprocess.run",
            return_value=SimpleNamespace(stdout="USR-SLOW slow\n"),
        ):
            with self.assertRaises(BseError) as cm:
                _probe_regexes([("USR-SLOW", "a", 0)])
            self.assertEqual(cm.exception.code, "E-PII-RULE-UNSAFE")


class CliTests(unittest.TestCase):
    # Verifies CLI _report formats rejected errors to stderr and _load configures logging from settings.
    def test_report_and_load(self):
        err = BseError("E-CFG-MISSING", "missing")
        stderr = io.StringIO()
        with patch("sys.stderr", stderr):
            cli._report(err)
        self.assertIn("status=REJECTED code=E-CFG-MISSING detail=missing", stderr.getvalue())

        settings = SimpleNamespace(logging={"level": "DEBUG"})
        args = SimpleNamespace(env="dev", user_settings="/tmp/user.toml")
        with (
            patch.object(cli, "load_settings", return_value=settings) as load,
            patch.object(cli.logs, "configure") as configure,
        ):
            self.assertIs(cli._load(args), settings)
        load.assert_called_once_with(env="dev", user_path="/tmp/user.toml")
        configure.assert_called_once_with("DEBUG")

    # Verifies cmd_extract handles success, settings load errors and context build errors.
    def test_extract_success_and_errors(self):
        args = SimpleNamespace(env="dev", user_settings=None, file="statement.xlsx", dry_run=True)
        settings = SimpleNamespace(database={"driver": "sqlite", "path": "test.sqlite3"})
        ctx = object()
        result = SimpleNamespace(summary=lambda: "extraction OK", exit_code=0)
        stdout = io.StringIO()
        with (
            patch.object(cli, "_load", return_value=settings),
            patch.object(cli, "build_context", return_value=ctx),
            patch.object(cli, "run_extract", return_value=result),
            patch("sys.stdout", stdout),
        ):
            self.assertEqual(cli.cmd_extract(args), 0)
        self.assertIn("extraction OK", stdout.getvalue())

        with (
            patch.object(cli, "_load", side_effect=BseError("E-CFG-MISSING")),
            patch("sys.stderr", io.StringIO()),
        ):
            self.assertEqual(cli.cmd_extract(args), BseError("E-CFG-MISSING").exit_code)
        with (
            patch.object(cli, "_load", return_value=settings),
            patch.object(cli, "build_context", side_effect=BseError("E-CFG-NOT-ALLOWED")),
            patch.object(cli, "_best_effort_audit"),
            patch("sys.stderr", io.StringIO()),
        ):
            self.assertEqual(cli.cmd_extract(args), BseError("E-CFG-NOT-ALLOWED").exit_code)

    # Verifies cmd_settings_validate and cmd_settings_show succeed with mocked settings and context.
    def test_settings_validate_and_show(self):
        args = SimpleNamespace(env="dev", user_settings=None)
        settings = SimpleNamespace(
            env="dev",
            warnings=[],
            logging={"level": "INFO"},
            watcher={"poll_seconds": 5},
            public_dict=lambda: {"database": {"driver": "sqlite"}},
            user_rules_file="rules.toml",
        )
        ctx = SimpleNamespace(
            region_code="PT",
            currency=SimpleNamespace(code="EUR", exponent=2),
            profile=SimpleNamespace(profile_id="pt_montepio_v1", version="1"),
            warnings=[],
            region_pack=SimpleNamespace(rules=[]),
            locale=SimpleNamespace(language="pt-PT", timezone="Europe/Lisbon"),
        )
        with (
            patch.object(cli, "_load", return_value=settings),
            patch.object(cli, "build_context", return_value=ctx),
            patch.object(cli, "builtin_rules", return_value=[]),
            patch.object(cli, "region_rules", return_value=[]),
            patch.object(cli, "user_rules", return_value=[]),
            patch("sys.stdout", io.StringIO()),
        ):
            self.assertEqual(cli.cmd_settings_validate(args), 0)
        with (
            patch.object(cli, "_load", return_value=settings),
            patch.object(cli, "build_context", return_value=ctx),
            patch("sys.stdout", io.StringIO()),
        ):
            self.assertEqual(cli.cmd_settings_show(args), 0)

    # Verifies cmd_audit_verify (valid chain) and cmd_db_migrate succeed with mocked repository.
    def test_audit_and_migration_commands(self):
        args = SimpleNamespace(env="dev", user_settings=None)
        settings = SimpleNamespace(database={"driver": "sqlite", "path": "test.sqlite3"}, env="dev")
        repo = Mock()
        repo.migrate.return_value = ["0001_core"]
        keys = SimpleNamespace(audit_key=b"key")
        with (
            patch.object(cli, "_load", return_value=settings),
            patch.object(cli, "load_keys", return_value=keys),
            patch.object(cli, "open_repository", return_value=repo),
            patch.object(cli, "AuditLogger") as audit,
            patch("sys.stdout", io.StringIO()),
        ):
            audit.return_value.verify_chain.return_value = (None, 3)
            self.assertEqual(cli.cmd_audit_verify(args), 0)
        with (
            patch.object(cli, "_load", return_value=settings),
            patch.object(cli, "open_repository", return_value=repo),
            patch("sys.stdout", io.StringIO()),
        ):
            self.assertEqual(cli.cmd_db_migrate(args), 0)

    # Verifies cmd_audit_verify returns exit code 5 for broken chains and propagates BseError exit codes.
    def test_audit_broken_and_bse_errors(self):
        args = SimpleNamespace(env="dev", user_settings=None)
        settings = SimpleNamespace(database={"driver": "sqlite", "path": "test.sqlite3"})
        repo = Mock()
        keys = SimpleNamespace(audit_key=b"key")
        with (
            patch.object(cli, "_load", return_value=settings),
            patch.object(cli, "load_keys", return_value=keys),
            patch.object(cli, "open_repository", return_value=repo),
            patch.object(cli, "AuditLogger") as audit,
            patch("sys.stderr", io.StringIO()),
        ):
            audit.return_value.verify_chain.return_value = (7, 9)
            self.assertEqual(cli.cmd_audit_verify(args), 5)
        with (
            patch.object(cli, "_load", side_effect=BseError("E-CFG-MISSING")),
            patch("sys.stderr", io.StringIO()),
        ):
            self.assertEqual(cli.cmd_audit_verify(args), BseError("E-CFG-MISSING").exit_code)

    # Verifies cmd_keys_init dev/force/prod guards and cli.main dispatch and exception mapping.
    def test_keys_init_and_main_dispatch(self):
        with (
            tempfile.TemporaryDirectory() as td,
            patch.dict(os.environ, {"BSE_KEY_DIR": td}, clear=False),
        ):
            args = SimpleNamespace(env="dev", force=False)
            self.assertEqual(cli.cmd_keys_init(args), 0)
            self.assertEqual(cli.cmd_keys_init(args), 2)
            args.force = True
            self.assertEqual(cli.cmd_keys_init(args), 0)
            args.env = "prod"
            self.assertEqual(cli.cmd_keys_init(args), 2)

        with patch.object(cli, "cmd_extract", return_value=0) as extract:
            self.assertEqual(cli.main(["extract", "statement.xlsx"]), 0)
            extract.assert_called_once()
        with (
            patch.object(cli, "cmd_extract", side_effect=ValueError("boom")),
            patch("sys.stderr", io.StringIO()),
        ):
            self.assertEqual(cli.main(["extract", "statement.xlsx"]), 1)
        with (
            patch.object(cli, "cmd_extract", side_effect=BseError("E-CFG-MISSING")),
            patch("sys.stderr", io.StringIO()),
        ):
            self.assertEqual(
                cli.main(["extract", "statement.xlsx"]), BseError("E-CFG-MISSING").exit_code
            )

    # Verifies _best_effort_audit records context failures safely and python -m bse exits with cli.main's code.
    def test_best_effort_audit_and_entrypoint(self):
        settings = SimpleNamespace(
            database={"driver": "sqlite", "path": "test.sqlite3"},
            env="dev",
            source={"region": "PT", "currency": "EUR", "profile_id": "pt_montepio_v1"},
        )
        repo = Mock()
        keys = SimpleNamespace(audit_key=b"key")
        with (
            patch.object(cli, "load_keys", return_value=keys),
            patch.object(cli, "open_repository", return_value=repo),
            patch.object(cli, "AuditLogger") as audit,
        ):
            cli._best_effort_audit(settings, BseError("E-CFG-NOT-ALLOWED"))
            audit.return_value.event.assert_called_once()
        with patch.object(cli, "load_keys", side_effect=RuntimeError("missing")):
            cli._best_effort_audit(settings, BseError("E-CFG-NOT-ALLOWED"))

        with patch("bse.cli.main", return_value=3):
            with self.assertRaises(SystemExit) as cm:
                runpy.run_module("bse.__main__", run_name="__main__")
            self.assertEqual(cm.exception.code, 3)

    # Verifies CLI dispatch for watch, db migrate (up to date) and audit verify subcommands.
    def test_watch_migration_and_dispatch_commands(self):
        args = SimpleNamespace(env="dev", user_settings=None, poll_seconds=7)
        settings = SimpleNamespace(
            database={"driver": "sqlite", "path": "test.sqlite3"}, user_rules_file="rules.toml"
        )
        repo = Mock()
        ctx = object()
        with (
            patch.object(cli, "_load", return_value=settings),
            patch.object(cli, "load_keys"),
            patch.object(cli, "build_context", return_value=ctx),
            patch.object(cli, "user_rules", return_value=[]),
            patch.object(cli, "open_repository", return_value=repo),
            patch.object(cli, "watch_inbox"),
        ):
            self.assertEqual(cli.cmd_watch(args), 0)

        migrate_args = SimpleNamespace(env="dev", user_settings=None)
        repo.migrate.return_value = []
        with (
            patch.object(cli, "_load", return_value=settings),
            patch.object(cli, "open_repository", return_value=repo),
            patch("sys.stdout", io.StringIO()),
        ):
            self.assertEqual(cli.cmd_db_migrate(migrate_args), 0)

        with patch.object(cli, "cmd_watch", return_value=0) as command:
            self.assertEqual(cli.main(["watch", "--poll-seconds", "7"]), 0)
            command.assert_called_once()
        with patch.object(cli, "cmd_db_migrate", return_value=0) as command:
            self.assertEqual(cli.main(["db", "migrate"]), 0)
            command.assert_called_once()
        with patch.object(cli, "cmd_audit_verify", return_value=0) as command:
            self.assertEqual(cli.main(["audit", "verify"]), 0)
            command.assert_called_once()

    # Verifies CLI extract, watch and settings error paths.
    def test_cli_extract_watch_and_settings_errors(self):
        env = Env()
        self.addCleanup(env.cleanup)
        env.migrate()
        settings = env.settings()
        env.context(settings)
        with patch.object(cli, "_load", return_value=settings), patch.dict(os.environ, env.environ):
            # cmd_extract run_extract BseError: non-interactive default (Enter) + every configured bank
            configured_banks = tuple(settings.banks)
            real_ask_bank = bank.ask_bank
            with (
                patch.object(
                    cli,
                    "ask_bank",
                    side_effect=lambda cfg, fn, **kw: real_ask_bank(
                        cfg, fn, ask=lambda _: "", **kw
                    ),
                ) as mock_ask,
                patch.object(cli, "run_extract", side_effect=BseError("E-FILE-PATH")),
                patch("sys.stderr", io.StringIO()),
            ):
                default_args = SimpleNamespace(
                    env="dev", user_settings=None, file="x.xlsx", dry_run=True, bank=None
                )
                self.assertEqual(cli.cmd_extract(default_args), EXIT_FILE_ERROR)
                if len(configured_banks) > 1:
                    mock_ask.assert_called_once()
                for bank_name in configured_banks:
                    with self.subTest(bank=bank_name):
                        bank_args = SimpleNamespace(
                            env="dev",
                            user_settings=None,
                            file="x.xlsx",
                            dry_run=True,
                            bank=bank_name,
                        )
                        self.assertEqual(cli.cmd_extract(bank_args), EXIT_FILE_ERROR)

            # cmd_watch KeyboardInterrupt and BseError
            wargs = SimpleNamespace(env="dev", user_settings=None, poll_seconds=5, bank=None)
            with (
                patch.object(cli, "watch_inbox", side_effect=KeyboardInterrupt),
                patch("sys.stdout", io.StringIO()),
            ):
                self.assertEqual(cli.cmd_watch(wargs), 0)
            with (
                patch.object(cli, "watch_inbox", side_effect=BseError("E-CFG-NOT-ALLOWED")),
                patch("sys.stderr", io.StringIO()),
            ):
                self.assertEqual(cli.cmd_watch(wargs), 2)

            # cmd_settings_validate and cmd_settings_show BseError
            sargs = SimpleNamespace(env="dev", user_settings=None)
            with (
                patch.object(cli, "_load", side_effect=BseError("E-CFG-MISSING")),
                patch("sys.stderr", io.StringIO()),
            ):
                self.assertEqual(cli.cmd_settings_validate(sargs), 2)
                self.assertEqual(cli.cmd_settings_show(sargs), 2)

    # Verifies CLI migrate and backfill command paths.
    def test_cli_migrate_and_backfill_commands(self):
        env = Env()
        self.addCleanup(env.cleanup)
        env.migrate()
        settings = env.settings()
        env.context(settings)
        sargs = SimpleNamespace(env="dev", user_settings=None)
        with patch.object(cli, "_load", return_value=settings), patch.dict(os.environ, env.environ):
            # cmd_db_migrate postgres migrator credentials & BseError
            pg_settings = SimpleNamespace(
                database={"driver": "postgres", "host": "h", "dbname": "d", "user": "u"},
                logging={"level": "INFO"},
                banks=("Montepio",),
            )
            pg_repo = Mock()
            pg_repo.migrate.return_value = []
            with (
                patch.object(cli, "_load", return_value=pg_settings),
                patch.dict(
                    os.environ, {"BSE_DB_MIGRATOR_USER": "mig", "BSE_DB_MIGRATOR_PASSWORD": "pw"}
                ),
                patch.object(cli, "open_repository", return_value=pg_repo) as open_repo,
                patch("sys.stdout", io.StringIO()),
            ):
                self.assertEqual(cli.cmd_db_migrate(sargs), 0)
                self.assertEqual(open_repo.call_args.args[0]["user"], "mig")
            with (
                patch.object(cli, "_load", side_effect=BseError("E-DB-CONNECT")),
                patch("sys.stderr", io.StringIO()),
            ):
                self.assertEqual(cli.cmd_db_migrate(sargs), 4)

            # cmd_db_backfill_source (sqlite, postgres migrator, BseError)
            bargs = SimpleNamespace(env="dev", user_settings=None, bank="Montepio")
            out = io.StringIO()
            with patch("sys.stdout", out):
                self.assertEqual(cli.cmd_db_backfill_source(bargs), 0)
            self.assertIn("source set on 0 transactions", out.getvalue())

            pg_repo._execute.return_value = [(2,)]
            with (
                patch.object(cli, "_load", return_value=pg_settings),
                patch.dict(
                    os.environ, {"BSE_DB_MIGRATOR_USER": "mig", "BSE_DB_MIGRATOR_PASSWORD": "pw"}
                ),
                patch.object(cli, "open_repository", return_value=pg_repo),
                patch("sys.stdout", io.StringIO()),
            ):
                self.assertEqual(cli.cmd_db_backfill_source(bargs), 0)
            with (
                patch.object(cli, "_load", side_effect=BseError("E-CFG-BANK")),
                patch("sys.stderr", io.StringIO()),
            ):
                self.assertEqual(cli.cmd_db_backfill_source(bargs), 2)

            # _bank_names with and without keys
            self.assertEqual(len(cli._bank_names(settings)), 1)
            with patch.object(cli, "load_keys", side_effect=BseError("E-KEY-MISSING")):
                self.assertEqual(cli._bank_names(settings), {})

    def _assert_cli_report_commands(self, env, settings):
        with patch.object(cli, "_load", return_value=settings), patch.dict(os.environ, env.environ):
            # cmd_report_place success, missing file, OSError
            src = env.tmp / "rep.xlsx"
            src.write_bytes(b"data")
            rdir = env.tmp / "reports"
            settings.reports["directory"] = str(rdir)
            settings.reports["folder"] = "bse"
            pargs = SimpleNamespace(env="dev", user_settings=None, file=str(src))
            out = io.StringIO()
            with patch("sys.stdout", out):
                self.assertEqual(cli.cmd_report_place(pargs), 0)
            self.assertIn("report placed:", out.getvalue())
            pargs.file = str(env.tmp / "nope.xlsx")
            with patch("sys.stderr", io.StringIO()):
                self.assertEqual(cli.cmd_report_place(pargs), 3)
            pargs.file = str(src)
            with (
                patch.object(cli.shutil, "copy2", side_effect=OSError("disk")),
                patch("sys.stderr", io.StringIO()),
            ):
                self.assertEqual(cli.cmd_report_place(pargs), 3)

            # cmd_report_verify pass/skip/fail/BseError
            vargs = SimpleNamespace(file="r.xlsx", all_transactions=False)
            with (
                patch.object(
                    cli, "check_report", return_value=[("a", True, "ok"), ("b", None, "skip")]
                ),
                patch("sys.stdout", io.StringIO()),
            ):
                self.assertEqual(cli.cmd_report_verify(vargs), 0)
            with (
                patch.object(cli, "check_report", return_value=[("a", False, "bad")]),
                patch("sys.stdout", io.StringIO()),
            ):
                self.assertEqual(cli.cmd_report_verify(vargs), 1)
            with (
                patch.object(cli, "check_report", side_effect=BseError("E-FILE-FORMAT")),
                patch("sys.stderr", io.StringIO()),
            ):
                self.assertEqual(cli.cmd_report_verify(vargs), 3)

            # cmd_report_generate missing template, no transactions, success w/ unmatched, failed check, OSError
            gargs = SimpleNamespace(
                env="dev",
                user_settings=None,
                template=str(env.tmp / "missing.xlsx"),
                date_from=None,
                date_to=None,
                plan=None,
            )
            with patch("sys.stderr", io.StringIO()):
                self.assertEqual(cli.cmd_report_generate(gargs), 3)
            tpl = env.tmp / "tpl.xlsx"
            tpl.write_bytes(b"tpl")
            gargs.template = str(tpl)
            with patch("sys.stderr", io.StringIO()):
                self.assertEqual(cli.cmd_report_generate(gargs), 3)
            fake_target = rdir / "bse" / "Dec.xlsx"
            fake_target.parent.mkdir(parents=True, exist_ok=True)
            with (
                patch.object(cli, "statement_range", return_value=(1, "2026-11-16", "2026-11-16")),
                patch("sys.stdout", io.StringIO()) as out,
            ):

                def keep_unmatched(_db, _tpl, target, _df, _dt, unmatched_path, *_a, **_kw):
                    unmatched_path.write_bytes(b"u")
                    return (target, [("c1", True, "ok")])

                with patch.object(cli, "create_verified_report", side_effect=keep_unmatched):
                    self.assertEqual(cli.cmd_report_generate(gargs), 0)
                self.assertIn("unmatched items:", out.getvalue())
            with (
                patch.object(cli, "statement_range", return_value=(1, "2026-11-16", "2026-11-16")),
                patch.object(
                    cli,
                    "create_verified_report",
                    return_value=(fake_target, [("c1", False, "bad")]),
                ),
                patch("sys.stdout", io.StringIO()),
                patch("sys.stderr", io.StringIO()),
            ):
                self.assertEqual(cli.cmd_report_generate(gargs), 1)
            with (
                patch.object(cli, "statement_range", side_effect=OSError("io")),
                patch("sys.stderr", io.StringIO()),
            ):
                self.assertEqual(cli.cmd_report_generate(gargs), 3)

    # Verifies CLI report, mapping, exclude and budget command paths.
    def test_cli_report_mapping_exclude_and_budget_commands(self):
        env = Env()
        self.addCleanup(env.cleanup)
        env.migrate()
        settings = env.settings()
        env.context(settings)
        self._assert_cli_report_commands(env, settings)
        with patch.object(cli, "_load", return_value=settings), patch.dict(os.environ, env.environ):
            # cmd_mapping, cmd_exclude, _with_repo BseError
            margs = SimpleNamespace(env="dev", user_settings=None, sub="seed", file="m.xlsx")
            with (
                patch.object(cli, "seed_from_workbook", return_value={"master": 1}),
                patch("sys.stdout", io.StringIO()),
            ):
                self.assertEqual(cli.cmd_mapping(margs), 0)
            with (
                patch.object(cli, "seed_from_workbook", side_effect=BseError("E-FILE-FORMAT")),
                patch("sys.stderr", io.StringIO()),
            ):
                self.assertEqual(cli.cmd_mapping(margs), 3)
            with patch("sys.stdout", io.StringIO()):
                self.assertEqual(
                    cli.cmd_exclude(
                        SimpleNamespace(env="dev", user_settings=None, category="Cash")
                    ),
                    0,
                )
            with (
                patch.object(cli, "_budget_context", side_effect=BseError("E-DB-SCHEMA")),
                patch("sys.stderr", io.StringIO()),
            ):
                self.assertEqual(
                    cli.cmd_exclude(
                        SimpleNamespace(env="dev", user_settings=None, category="Cash")
                    ),
                    4,
                )
                self.assertEqual(
                    cli._with_repo(SimpleNamespace(env="dev", user_settings=None), lambda _r: None),
                    4,
                )

            # cmd_budget import, category missing, income change amount/no-args, unsupported action
            bfile = test_budget.workbook(env.tmp / "b.xlsx")
            out = io.StringIO()
            with patch("sys.stdout", out):
                self.assertEqual(
                    cli.cmd_budget(
                        SimpleNamespace(
                            env="dev",
                            user_settings=None,
                            budget_kind="import",
                            budget_action="import",
                            file=str(bfile),
                            replace=True,
                        )
                    ),
                    0,
                )
            self.assertIn("plans=2", out.getvalue())
            with patch("sys.stderr", io.StringIO()):
                self.assertEqual(
                    cli.cmd_budget(
                        SimpleNamespace(
                            env="dev",
                            user_settings=None,
                            budget_kind="item",
                            budget_action="add",
                            description="x",
                            major="No",
                            minor="No",
                            frequency="Monthly",
                            amount="10",
                        )
                    ),
                    1,
                )
                self.assertEqual(
                    cli.cmd_budget(
                        SimpleNamespace(
                            env="dev",
                            user_settings=None,
                            budget_kind="income",
                            budget_action="change",
                            id=1,
                            description=None,
                            amount=None,
                        )
                    ),
                    1,
                )
                self.assertEqual(
                    cli.cmd_budget(
                        SimpleNamespace(
                            env="dev",
                            user_settings=None,
                            budget_kind="other",
                            budget_action="other",
                        )
                    ),
                    1,
                )
            with patch("sys.stdout", io.StringIO()):
                self.assertEqual(
                    cli.cmd_budget(
                        SimpleNamespace(
                            env="dev",
                            user_settings=None,
                            budget_kind="income",
                            budget_action="change",
                            id=1,
                            description=None,
                            amount="12.34",
                        )
                    ),
                    0,
                )


if __name__ == "__main__":
    unittest.main()
