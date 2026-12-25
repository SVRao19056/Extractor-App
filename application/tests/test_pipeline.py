import json
import os
import sqlite3
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.dirname(__file__))

from bse.audit import AuditLogger
from bse.errors import BseError
from bse.persistence import open_repository
from bse.persistence.sqlite import SqliteRepository
from bse.settings import load_keys
from helpers import ACCOUNT, HOLDER, HEADINGS, PROJECT, TXNS, Env, key, make_workbook, zip_with_extra


class Base(unittest.TestCase):
    def make_env(self, **kw):
        self.env = Env(**kw)
        self.addCleanup(self.env.cleanup)
        self.env.migrate()
        return self.env


class LoadTests(Base):
    # Verifies migration 0003 preserves existing statements/transactions and allows statement revisions.
    def test_revision_migration_preserves_legacy_statement_rows(self):
        e = Env()
        self.addCleanup(e.cleanup)
        con = sqlite3.connect(e.db)
        self.addCleanup(con.close)
        con.execute("PRAGMA foreign_keys = ON")
        for migration in ("0001_core.sql", "0002_view_pt_montepio_v1.sql"):
            sql = (PROJECT.parent / "database" / "migrations" / "sqlite" / migration).read_text(encoding="utf-8")
            con.executescript(sql)
        con.execute(
            """INSERT INTO extract_run
               (run_id, started_at, environment, app_version, profile_id, profile_version, region_code,
                currency_code, settings_digest, hmac_key_id, input_file_sha256, input_file_name, status)
               VALUES ('run-legacy', '2026-11-29T00:00:00Z', 'dev', '0.1.0', 'profile', '1', 'PT',
                       'EUR', 'digest', 'key1', 'sha256', 'statement.xlsx', 'COMPLETED')"""
        )
        con.execute(
            """INSERT INTO statement
               (statement_id, run_id, region_code, currency_code, account_hash, holder_hash, hmac_key_id,
                period_from, period_to)
               VALUES ('statement-legacy', 'run-legacy', 'PT', 'EUR', 'account', 'holder', 'key1',
                       '2026-11-15', '2026-11-24')"""
        )
        con.execute(
            """INSERT INTO statement_transaction
               (statement_id, row_no, movement_date, value_date, description, amount_minor,
                ledger_balance_minor, row_fingerprint)
               VALUES ('statement-legacy', 10, '2026-11-16', '2026-11-16', 'synthetic', -100, 1000, 'fp1')"""
        )
        con.commit()
        migration = (PROJECT.parent / "database" / "migrations" / "sqlite" /
                     "0003_statement_revisions_and_run_outcomes.sql").read_text(encoding="utf-8")
        con.executescript(migration)
        self.assertEqual(con.execute("SELECT statement_id FROM statement").fetchall(), [("statement-legacy",)])
        self.assertEqual(con.execute("SELECT statement_id, row_fingerprint FROM statement_transaction").fetchall(),
                         [("statement-legacy", "fp1")])
        self.assertEqual(con.execute("PRAGMA foreign_key_check").fetchall(), [])
        con.execute(
            """INSERT INTO statement
               (statement_id, run_id, region_code, currency_code, account_hash, holder_hash, hmac_key_id,
                period_from, period_to)
               VALUES ('statement-revision', 'run-legacy', 'PT', 'EUR', 'account', 'holder', 'key1',
                       '2026-11-15', '2026-11-24')"""
        )
        con.commit()
        con.close()

    # Verifies end-to-end extraction loads statement metadata, minor-unit amounts, balances and COMPLETED run status.
    def test_loads_statement_and_rows(self):  # T-01, AC-01, AC-03, AC-09
        e = self.make_env(user_words=["LAR SANTA CASA"], user_regex=[(r"REF\s?\d{6,}", "flag")])
        e.workbook()
        r = e.run("statement.xlsx")
        self.assertEqual((r.status, r.code, r.rows_read, r.rows_loaded), ("COMPLETED", "", len(TXNS), len(TXNS)))
        self.assertEqual(e.sql("SELECT COUNT(*) FROM statement")[0][0], 1)
        self.assertEqual(e.sql("SELECT COUNT(*) FROM statement_transaction")[0][0], len(TXNS))
        cur, region, period = e.sql("SELECT currency_code, region_code, period_from || '/' || period_to FROM statement")[0]
        self.assertEqual((cur, region, period), ("EUR", "PT", "2026-11-15/2026-11-24"))
        amounts = [x[0] for x in e.sql("SELECT amount_minor FROM statement_transaction ORDER BY row_no")]
        self.assertEqual(amounts, [t[2] for t in TXNS])           # integers, e.g. -8,99 stored as -899
        self.assertIn(-123450, amounts)                            # -1.234,50 parsed with thousands separator
        self.assertEqual(e.sql("SELECT ledger_balance_minor FROM statement")[0][0], 27552)
        self.assertEqual(e.sql("SELECT status, rows_loaded FROM extract_run")[0], ("COMPLETED", len(TXNS)))
        self.assertEqual(r.warnings, {})                           # running balance reconciles, period respected

    # Verifies source column headings are recorded in source_heading_map and exposed by the profile view.
    def test_source_headings_kept_in_map_and_view(self):  # C-02, FR-05
        e = self.make_env()
        e.workbook()
        e.run("statement.xlsx")
        heads = [x[0] for x in e.sql("SELECT source_heading FROM source_heading_map ORDER BY ordinal")]
        self.assertEqual(heads, HEADINGS)
        con = sqlite3.connect(e.db)
        cur = con.execute('SELECT * FROM v_transaction_pt_montepio_v1 LIMIT 1')
        self.assertEqual([d[0] for d in cur.description][1:], HEADINGS)
        con.close()

    # Verifies no plaintext holder name, account number, NIF, phone, card, email or IBAN appears in the DB or summary.
    def test_no_plaintext_identifiers_anywhere(self):  # T-02, AC-02, FR-07
        e = self.make_env()
        e.workbook(name=f"extrato {HOLDER}.xlsx")
        r = e.run(f"extrato {HOLDER}.xlsx")
        self.assertEqual(r.status, "COMPLETED")
        data = e.db_bytes()
        for needle in (HOLDER, "MARIA", "TESTE SILVA", ACCOUNT, ACCOUNT.replace(" ", ""), "123456789",
                       "912345678", "4111 1111", "joao.teste", "PT50000201231234567890154"):
            self.assertNotIn(needle.encode(), data, needle)
        self.assertNotIn("MARIA", r.summary())
        name = e.sql("SELECT input_file_name FROM extract_run")[0][0]
        self.assertNotIn("MARIA", name)
        hh, ah = e.sql("SELECT holder_hash, account_hash FROM statement")[0]
        self.assertEqual((len(hh), len(ah)), (64, 64))

    # Verifies description PII is tokenised across all rule sources and pii_finding stores no raw matched text.
    def test_pii_in_description_is_tokenised_and_findings_stored_without_text(self):  # T-06, AC-06
        e = self.make_env(user_words=["LAR SANTA CASA"], user_regex=[(r"REF\s?\d{6,}", "flag")])
        e.workbook()
        e.run("statement.xlsx")
        desc = {x[0]: x[1] for x in e.sql("SELECT row_no, description FROM statement_transaction")}
        self.assertEqual(desc[10], "COMPRA 1234 PADARIA CENTRAL")           # untouched when nothing found
        self.assertIn("[PII:TAX_ID:", desc[12])
        self.assertIn("[PII:BANK_ACCOUNT:", desc[13])
        self.assertIn("[PII:PHONE:", desc[14])
        self.assertIn("[PII:CARD:", desc[15])
        self.assertIn("[PII:EMAIL:", desc[16])
        self.assertIn("[PII:PERSON_NAME:", desc[11])                           # holder name from the header
        self.assertNotIn("REF 123456", desc[19])                               # findings are always redacted in descriptions
        self.assertIn("[PII:CUSTOM:", desc[19])
        self.assertIn("[PII:PERSON_NAME:", desc[19])                           # user word list redacts
        self.assertEqual(e.sql("SELECT pii_flag FROM statement_transaction WHERE row_no = 10")[0][0], 0)
        rows = e.sql("SELECT rule_source, category, token FROM pii_finding")
        sources = {r[0] for r in rows}
        self.assertTrue({"header_seed", "region", "builtin", "user"} <= sources)
        cols = [c[1] for c in e.sql("PRAGMA table_info(pii_finding)")]
        self.assertFalse({"text", "value", "match", "original"} & set(cols))

    # Verifies detected PII in transaction descriptions is still redacted even when global pii.action is 'flag'.
    def test_description_pii_is_redacted_when_global_action_is_flag(self):
        e = self.make_env(pii_action="flag")
        e.workbook()
        e.run("statement.xlsx")
        desc = e.sql("SELECT description FROM statement_transaction WHERE row_no = 12")[0][0]
        self.assertNotIn("123456789", desc)
        self.assertIn("[PII:TAX_ID:", desc)
        action = e.sql(
            "SELECT action FROM pii_finding WHERE field_name = 'description' AND category = 'TAX_ID'"
        )[0][0]
        self.assertEqual(action, "redact")

    # Verifies a slash-delimited merchant trip ID is not falsely flagged or redacted as ACCOUNT_LIKE PII.
    def test_slash_delimited_trip_identifier_is_not_redacted(self):
        e = self.make_env()
        description = "COMPRA BOLT.EU/O/123456788"
        e.workbook(txns=[("2026-11-16", description, -899)])
        self.assertEqual(e.run("statement.xlsx").status, "COMPLETED")
        self.assertEqual(e.sql("SELECT description FROM statement_transaction")[0][0], description)

    # Verifies SQL injection payloads in transaction descriptions are stored literally via parameterised queries.
    def test_sql_metacharacters_stored_literally(self):  # T-12, SEC-06
        e = self.make_env()
        e.workbook()
        e.run("statement.xlsx")
        self.assertEqual(e.sql("SELECT description FROM statement_transaction WHERE row_no = 18")[0][0],
                         "'; DROP TABLE statement; --")
        self.assertEqual(e.sql("SELECT COUNT(*) FROM statement")[0][0], 1)

    # Verifies re-importing identical transaction data under a new filename is recorded as DUPLICATE/NO_ACTION.
    def test_duplicate_is_skipped(self):  # T-08, AC-08
        e = self.make_env()
        e.workbook()
        r1 = e.run("statement.xlsx")
        self.assertEqual(r1.status, "COMPLETED")
        e.workbook("renamed.xlsx")
        r2 = e.run("renamed.xlsx")
        self.assertEqual((r2.status, r2.exit_code), ("DUPLICATE", 0))
        self.assertEqual(e.sql("SELECT COUNT(*) FROM statement")[0][0], 1)
        self.assertEqual(e.sql("SELECT COUNT(*) FROM statement_transaction")[0][0], len(TXNS))
        self.assertEqual([x[0] for x in e.sql("SELECT status FROM extract_run ORDER BY started_at, rowid")],
                         ["COMPLETED", "DUPLICATE"])
        self.assertEqual(e.sql("SELECT outcome, rows_added FROM v_import_run WHERE run_id = ?", (r1.run_id,))[0],
                         ("SUCCESS", len(TXNS)))
        self.assertEqual(e.sql("SELECT outcome, rows_added FROM v_import_run WHERE run_id = ?", (r2.run_id,))[0],
                         ("NO_ACTION", 0))
        self.assertEqual(e.sql("SELECT import_file_name FROM v_import_run WHERE run_id = ?", (r2.run_id,))[0][0],
                         "renamed.xlsx")

    # Verifies a revised statement imports only changed rows as a new statement revision without duplicating prior rows.
    def test_changed_rows_are_imported_without_readding_duplicate_rows(self):
        e = self.make_env()
        e.workbook()
        self.assertEqual(e.run("statement.xlsx").status, "COMPLETED")
        revised = list(TXNS)
        revised[0] = (revised[0][0], revised[0][1] + " ONLINE", revised[0][2])
        e.workbook("revision.xlsx", txns=revised)
        result = e.run("revision.xlsx")
        self.assertEqual(result.status, "COMPLETED")
        self.assertEqual(result.duplicate_rows, len(TXNS) - 1)
        self.assertEqual(result.rows_loaded, 1)
        self.assertEqual(e.sql("SELECT COUNT(*) FROM statement")[0][0], 2)
        self.assertEqual(e.sql("SELECT COUNT(*) FROM statement_transaction")[0][0], len(TXNS) + 1)

    # Verifies a file with both existing and new transactions skips duplicates and imports only the new rows.
    def test_partial_duplicate_rows_are_skipped_and_new_rows_imported(self):
        e = self.make_env()
        e.workbook()
        self.assertEqual(e.run("statement.xlsx").status, "COMPLETED")
        incoming = [TXNS[0], ("2026-11-25", "NEW PARTIAL TRANSACTION", -777)]
        e.workbook("partial.xlsx", txns=incoming)
        result = e.run("partial.xlsx")
        self.assertEqual(result.status, "COMPLETED")
        self.assertEqual(result.duplicate_rows, 1)
        self.assertEqual(result.rows_loaded, 1)
        self.assertEqual(e.sql("SELECT COUNT(*) FROM statement_transaction")[0][0], len(TXNS) + 1)

    # Verifies duplicate matching uses multiset occurrence counts so a second identical row in the file is imported.
    def test_duplicate_occurrences_use_database_counts(self):
        e = self.make_env()
        e.workbook()
        self.assertEqual(e.run("statement.xlsx").status, "COMPLETED")

        duplicate = TXNS[0]
        e.workbook("occurrences.xlsx", txns=[duplicate, duplicate])
        result = e.run("occurrences.xlsx")

        self.assertEqual(result.status, "COMPLETED")
        self.assertEqual(result.duplicate_rows, 1)
        self.assertEqual(result.rows_loaded, 1)
        self.assertEqual(e.sql("SELECT COUNT(*) FROM statement_transaction")[0][0], len(TXNS) + 1)

    # Verifies an unexpected error during write rolls back the partial statement and allows a subsequent retry.
    def test_failed_import_rolls_back_and_retry_succeeds(self):
        e = self.make_env()
        e.workbook()
        fail_once = {"pending": True}

        def failing_repository(cfg, environ):
            repo = open_repository(cfg, environ)
            if fail_once["pending"]:
                fail_once["pending"] = False

                def fail_transaction(_):
                    raise RuntimeError("synthetic write failure")

                repo.insert_transaction = fail_transaction
            return repo

        with mock.patch("bse.pipeline.open_repository", side_effect=failing_repository):
            failed = e.run("statement.xlsx")

        self.assertEqual(failed.status, "FAILED")
        self.assertEqual(e.sql("SELECT COUNT(*) FROM statement")[0][0], 0)
        self.assertEqual(e.sql("SELECT COUNT(*) FROM statement_transaction")[0][0], 0)

        retried = e.run("statement.xlsx")
        self.assertEqual(retried.status, "COMPLETED")
        self.assertEqual(e.sql("SELECT COUNT(*) FROM statement")[0][0], 1)
        self.assertEqual(e.sql("SELECT COUNT(*) FROM statement_transaction")[0][0], len(TXNS))

    # Verifies --dry-run validates and audits RUN_DRY without writing statements, runs or moving the inbox file.
    def test_dry_run_writes_no_data(self):  # FR-19
        e = self.make_env()
        e.workbook()
        r = e.run("statement.xlsx", dry_run=True)
        self.assertEqual(r.status, "DRY_RUN")
        self.assertEqual(e.sql("SELECT COUNT(*) FROM statement")[0][0], 0)
        self.assertEqual(e.sql("SELECT COUNT(*) FROM extract_run")[0][0], 0)
        self.assertIn("RUN_DRY", [x[0] for x in e.sql("SELECT event_type FROM audit_event")])
        self.assertTrue((e.inbox / "statement.xlsx").exists())

    # Verifies a mid-load DB write error rolls back statement, transactions, findings and headings atomically.
    def test_atomic_load(self):  # T-13, FR-16
        e = self.make_env()
        e.workbook()
        calls = {"n": 0}
        real = SqliteRepository.insert_transaction

        def flaky(self_, data):
            calls["n"] += 1
            if calls["n"] == 5:
                raise BseError("E-DB-WRITE", "injected")
            return real(self_, data)

        with mock.patch.object(SqliteRepository, "insert_transaction", flaky):
            r = e.run("statement.xlsx")
        self.assertEqual((r.status, r.code, r.exit_code), ("FAILED", "E-DB-WRITE", 4))
        for table in ("statement", "statement_transaction", "pii_finding", "source_heading_map"):
            self.assertEqual(e.sql(f"SELECT COUNT(*) FROM {table}")[0][0], 0, table)
        self.assertEqual(e.sql("SELECT status, reason_code FROM extract_run")[0], ("FAILED", "E-DB-WRITE"))
        self.assertEqual(e.sql("SELECT outcome, rows_added FROM v_import_run")[0], ("FAILURE", 0))
        self.assertTrue((e.inbox / "statement.xlsx").exists())          # left in the inbox for retry

    # Verifies after_success='delete' removes the inbox file and 'archive' moves it to the processed folder.
    def test_after_success_delete_and_archive(self):
        for rule in ("delete", "archive"):
            e = self.make_env()
            cfg = (e.cfg / "settings" / "dev.toml")
            cfg.write_text(cfg.read_text().replace('after_success = "keep"', f'after_success = "{rule}"'))
            e.workbook()
            self.assertEqual(e.run("statement.xlsx").status, "COMPLETED")
            self.assertFalse((e.inbox / "statement.xlsx").exists())
            self.assertEqual(len(list((e.tmp / "processed").glob("*.xlsx"))), 1 if rule == "archive" else 0)


class RejectionTests(Base):
    def assertRejected(self, env, name, code, quarantined=True):
        r = env.run(name)
        self.assertEqual((r.status, r.code), ("REJECTED", code))
        self.assertEqual(env.sql("SELECT COUNT(*) FROM statement")[0][0], 0)
        self.assertEqual(env.sql("SELECT status, reason_code FROM extract_run")[0], ("REJECTED", code))
        self.assertEqual(env.sql("SELECT outcome, rows_added FROM v_import_run")[0], ("FAILURE", 0))
        q = (list(env.quarantine.glob("*.error")) if env.quarantine.exists() else [])
        self.assertEqual(len(q), 1 if quarantined else 0)
        if quarantined:
            self.assertFalse((env.inbox / name).exists())
            reason = next(env.quarantine.glob("*.reason")).read_text().strip()
            self.assertEqual(reason, code)
            if os.name != "nt":
                self.assertEqual(q[0].stat().st_mode & 0o077, 0)        # owner-only
        return r

    # Verifies a statement whose currency differs from user settings is rejected and quarantined with E-CURRENCY-MISMATCH.
    def test_currency_in_file_differs_from_setting(self):  # T-04, AC-04, FR-10
        e = self.make_env()
        e.workbook(currency="USD")
        self.assertRejected(e, "statement.xlsx", "E-CURRENCY-MISMATCH")

    # Verifies amounts formatted in a different locale are rejected with E-PARSE-MONEY rather than guessed.
    def test_wrong_locale_is_rejected_not_guessed(self):  # AC-09, RISK-04
        e = self.make_env()
        e.workbook(amount_override="1,234.50")
        self.assertRejected(e, "statement.xlsx", "E-PARSE-MONEY")

    # Verifies renamed or reordered table column headings are rejected with E-LAYOUT-HEADER-MISMATCH.
    def test_heading_renamed_or_reordered(self):  # T-18, FR-03
        e = self.make_env()
        e.workbook(headings=["DATA MOV.", "DATA VALOR", "DESCRICAO", "IMPORTÂNCIA", "SALDO CONTABILÍSTICO"])
        self.assertRejected(e, "statement.xlsx", "E-LAYOUT-HEADER-MISMATCH")
        e2 = self.make_env()
        e2.workbook(headings=["DATA VALOR", "DATA MOV."] + HEADINGS[2:])
        self.assertRejected(e2, "statement.xlsx", "E-LAYOUT-HEADER-MISMATCH")

    # Verifies data rows appearing after a blank row are rejected with E-LAYOUT-GAP.
    def test_gap_between_data_rows(self):
        e = self.make_env()
        e.workbook(extra_rows=[[None] * 5, ["2026-11-24", "2026-11-24", "X", "1,00", "2,00"]])
        self.assertRejected(e, "statement.xlsx", "E-LAYOUT-GAP")

    # Verifies macros, external links, non-zip/xls fakes, zip bombs and path-traversal entries are rejected.
    def test_hostile_workbooks(self):  # T-11, SEC-04, SEC-05
        e = self.make_env()
        base = make_workbook(e.tmp / "base.xlsx")
        zip_with_extra(base, e.inbox / "macro.xlsx", {"xl/vbaProject.bin": b"x"})
        self.assertRejected(e, "macro.xlsx", "E-FILE-MACRO")
        e = self.make_env()
        base = make_workbook(e.tmp / "base.xlsx")
        zip_with_extra(base, e.inbox / "links.xlsx", {"xl/externalLinks/externalLink1.xml": b"<x/>"})
        self.assertRejected(e, "links.xlsx", "E-FILE-LINKS")
        e = self.make_env()
        (e.inbox / "fake.xlsx").write_bytes(b"not a workbook at all")
        self.assertRejected(e, "fake.xlsx", "E-FILE-FORMAT")
        e = self.make_env()
        (e.inbox / "statement.xls").write_bytes(b"PK\x03\x04")
        self.assertRejected(e, "statement.xls", "E-FILE-FORMAT")
        e = self.make_env()
        base = make_workbook(e.tmp / "base.xlsx")
        zip_with_extra(base, e.inbox / "bomb.xlsx", {"xl/bomb.xml": b"0" * 20_000_000})
        self.assertRejected(e, "bomb.xlsx", "E-FILE-STRUCTURE")
        e = self.make_env()
        base = make_workbook(e.tmp / "base.xlsx")
        zip_with_extra(base, e.inbox / "trav.xlsx", {"../evil.xml": b"x"})
        self.assertRejected(e, "trav.xlsx", "E-FILE-STRUCTURE")

    # Verifies files outside the inbox, path traversal, symlinks and missing files are rejected without moving them.
    def test_path_checks(self):  # SEC-05
        e = self.make_env()
        outside = make_workbook(e.tmp / "outside.xlsx")
        r = e.run(str(outside))
        self.assertEqual((r.status, r.code), ("REJECTED", "E-FILE-PATH"))
        self.assertTrue(outside.exists())                               # never moved: it is not in the inbox
        r = e.run(str(e.inbox / ".." / "outside.xlsx"))
        self.assertEqual(r.code, "E-FILE-PATH")
        link = e.inbox / "link.xlsx"
        try:
            link.symlink_to(outside)
        except OSError as exc:
            if getattr(exc, "winerror", None) == 1314:
                self.skipTest("symlink creation requires Windows developer mode or elevated privileges")
            raise
        self.assertEqual(e.run("link.xlsx").code, "E-FILE-PATH")
        self.assertEqual(e.run("missing.xlsx").code, "E-FILE-PATH")
        self.assertEqual(e.sql("SELECT COUNT(*) FROM statement")[0][0], 0)

    # Verifies lowered user limits on file bytes, rows and description length are enforced during extraction.
    def test_size_and_row_limits_user_may_only_lower(self):  # SEC-10
        e = self.make_env(limits={"max_file_bytes": 2000})
        e.workbook()
        self.assertRejected(e, "statement.xlsx", "E-FILE-TOO-LARGE")
        e = self.make_env(limits={"max_rows": 5})
        e.workbook()
        self.assertRejected(e, "statement.xlsx", "E-FILE-TOO-LARGE")
        e = self.make_env(limits={"max_description_chars": 10})
        e.workbook()
        self.assertRejected(e, "statement.xlsx", "E-PARSE-TOO-LONG")

    # Verifies ASCII control chars are rejected while tabs, CR and LF newlines remain permitted in descriptions.
    def test_control_characters_rejected_but_newlines_kept(self):
        from bse.reader import check_cells
        limits = {"max_cell_chars": 100}
        for bad in ("COMPRA\x07X", "A\x1fB", "A\x00B"):
            with self.assertRaises(BseError) as cm:
                check_cells([(bad,)], limits)
            self.assertEqual(cm.exception.code, "E-PARSE-CONTROL-CHAR")
        check_cells([("LINHA1\nLINHA2\tX\r",)], limits)
        e = self.make_env()
        e.workbook(txns=[("2026-11-16", "LINHA1\nLINHA2", -899)])
        self.assertEqual(e.run("statement.xlsx").status, "COMPLETED")
        self.assertEqual(e.sql("SELECT description FROM statement_transaction")[0][0], "LINHA1\nLINHA2")

    # Verifies running-balance mismatches reject and quarantine the file when validation.reconcile is 'reject'.
    def test_reconcile_can_reject(self):
        e = self.make_env()
        cfg = e.cfg / "settings" / "base.toml"
        cfg.write_text(cfg.read_text().replace('reconcile = "warn"', 'reconcile = "reject"'))
        make_workbook(e.inbox / "statement.xlsx")
        import openpyxl
        wb = openpyxl.load_workbook(e.inbox / "statement.xlsx")
        wb.active["E12"] = "1,00"
        wb.save(e.inbox / "statement.xlsx")
        self.assertRejected(e, "statement.xlsx", "E-RECON")

    # Verifies running-balance mismatches emit W-RECON-MISMATCH warnings while completing under default settings.
    def test_reconcile_mismatch_is_a_warning_by_default(self):
        e = self.make_env()
        make_workbook(e.inbox / "statement.xlsx")
        import openpyxl
        wb = openpyxl.load_workbook(e.inbox / "statement.xlsx")
        wb.active["E12"] = "1,00"
        wb.save(e.inbox / "statement.xlsx")
        r = e.run("statement.xlsx")
        self.assertEqual(r.status, "COMPLETED")
        self.assertEqual(r.warnings.get("W-RECON-MISMATCH"), 2)


class ConfigTests(Base):
    # Verifies invalid/unsupported regions, currencies, profiles and path-like IDs fail build_context with typed codes.
    def test_unsupported_region_currency_profile(self):  # AC-05, FR-02
        from bse.settings import load_settings
        from bse.context import build_context
        for kwargs, code in [({"region": "ZZ"}, "E-CFG-REGION-UNSUPPORTED"),
                             ({"region": "pt"}, "E-CFG-REGION-UNSUPPORTED"),
                             ({"currency": "XXX"}, "E-CFG-CURRENCY-UNKNOWN"),
                             ({"currency": "USD"}, "E-CFG-PROFILE-MISMATCH"),
                             ({"profile": "nope_profile"}, "E-CFG-PROFILE-MISMATCH"),
                             ({"profile": "../../etc/passwd"}, "E-CFG-PROFILE-MISMATCH"),
                             ({"region": "../PT"}, "E-CFG-REGION-UNSUPPORTED")]:
            e = Env(**kwargs)
            self.addCleanup(e.cleanup)
            with self.assertRaises(BseError) as cm:
                build_context(e.settings())
            self.assertEqual(cm.exception.code, code, kwargs)

    # Verifies the default PT/EUR/pt_montepio_v1 configuration resolves to the expected SourceContext.
    def test_region_and_currency_drive_context(self):
        e = Env()
        self.addCleanup(e.cleanup)
        ctx = e.context()
        self.assertEqual((ctx.region_code, ctx.currency.code, ctx.currency.exponent), ("PT", "EUR", 2))
        self.assertEqual(ctx.locale.decimal_separator, ",")
        self.assertEqual(ctx.warnings, ())

    # Verifies adding a new region and profile TOML supports US/USD parsing with no code changes.
    def test_second_profile_other_region_and_currency(self):
        """A new region, currency and profile need only files, no code (ADR-05)."""
        e = Env(region="US", currency="USD", profile="us_test_v1")
        self.addCleanup(e.cleanup)
        prof = (PROJECT / "profiles" / "pt_montepio_v1.toml").read_text(encoding="utf-8")
        prof = (prof.replace('id = "pt_montepio_v1"', 'id = "us_test_v1"').replace('["PT"]', '["US"]')
                .replace('["EUR"]', '["USD"]').replace('decimal_separator    = ","', 'decimal_separator    = "."')
                .replace('thousands_separators = [".", " ", "\\u00a0", "\\u202f"]', 'thousands_separators = [","]')
                .replace('day_first            = true', 'day_first            = false')
                .replace('"%d-%m-%Y", "%d/%m/%Y"', '"%m/%d/%Y"').replace("Europe/Lisbon", "America/New_York"))
        (e.cfg / "profiles" / "us_test_v1.toml").write_text(prof, encoding="utf-8")
        (e.cfg / "regions" / "US.toml").write_text(
            'schema_version = 1\n[region]\ncode = "US"\nversion = "0.0.1"\nusual_currencies = ["USD"]\n')
        ctx = e.context()
        self.assertEqual((ctx.region_code, ctx.currency.code, ctx.locale.decimal_separator), ("US", "USD", "."))
        from bse.parsing.money import parse_money
        self.assertEqual(parse_money("1,234.50", ctx.currency.exponent, ctx.locale), 123450)

    # Verifies a currency supported by the profile but absent from the region's usual list emits W-CFG-UNUSUAL-CURRENCY.
    def test_unusual_currency_warns(self):
        e = Env(currency="USD")
        self.addCleanup(e.cleanup)
        p = e.cfg / "profiles" / "pt_montepio_v1.toml"
        p.write_text(p.read_text(encoding="utf-8").replace('supported_currencies = ["EUR"]', 'supported_currencies = ["EUR", "USD"]'), encoding="utf-8")
        self.assertEqual(e.context().warnings, ("W-CFG-UNUSUAL-CURRENCY",))

    # Verifies user_settings.toml cannot override disallowed sections or forbidden locale overrides.
    def test_user_layer_allow_list(self):  # T-10, SEC-10
        from bse.settings import load_settings
        for extra, code in [('[database]\npath = "/tmp/x"', "E-CFG-NOT-ALLOWED"),
                            ('[hashing]\ntoken_hex_len = 8', "E-CFG-NOT-ALLOWED"),
                            ('[logging]\nlevel = "DEBUG"', "E-CFG-NOT-ALLOWED"),
                            ('[source.overrides]\ndecimal_separator = "."', "E-CFG-NOT-ALLOWED")]:
            e = Env(extra_user=extra)
            self.addCleanup(e.cleanup)
            with self.assertRaises(BseError) as cm:
                e.context(e.settings())
            self.assertEqual(cm.exception.code, code, extra)

    # Verifies user_settings.toml cannot raise configured limits or introduce unknown sections.
    def test_user_cannot_raise_limits_or_enable_unknown_keys(self):
        e = Env(limits={"max_rows": 10**9})
        self.addCleanup(e.cleanup)
        with self.assertRaises(BseError) as cm:
            e.settings()
        self.assertEqual(cm.exception.code, "E-CFG-NOT-ALLOWED")
        e = Env(extra_user="[surprise]\nx = 1")
        self.addCleanup(e.cleanup)
        with self.assertRaises(BseError) as cm:
            e.settings()
        self.assertEqual(cm.exception.code, "E-CFG-NOT-ALLOWED")

    # Verifies pii.action='flag' warns with W-PII-FLAG-ONLY when allowed and fails when disallowed by the env.
    def test_flag_only_requires_environment_permission(self):
        e = Env(pii_action="flag")
        self.addCleanup(e.cleanup)
        self.assertIn("W-PII-FLAG-ONLY", e.settings().warnings)
        dev = e.cfg / "settings" / "dev.toml"
        dev.write_text(dev.read_text().replace("allow_flag_only = true", "allow_flag_only = false"))
        with self.assertRaises(BseError) as cm:
            e.settings()
        self.assertEqual(cm.exception.code, "E-CFG-NOT-ALLOWED")

    # Verifies missing environment selection or missing user_settings.toml fails with E-CFG-MISSING.
    def test_missing_environment_or_user_settings(self):
        from bse.settings import load_settings
        e = Env()
        self.addCleanup(e.cleanup)
        with self.assertRaises(BseError) as cm:
            load_settings(env=None, user_path=e.user, config_dir=e.cfg, environ={})
        self.assertEqual(cm.exception.code, "E-CFG-MISSING")
        with self.assertRaises(BseError) as cm:
            load_settings(env="dev", user_path=e.tmp / "nope.toml", config_dir=e.cfg, environ={})
        self.assertEqual(cm.exception.code, "E-CFG-MISSING")

    @unittest.skipIf(os.name == "nt", "POSIX permissions")
    # Verifies group/world-readable user settings or rules files are rejected on POSIX systems.
    def test_open_permissions_refused(self):
        e = Env(user_words=["X NAME"])
        self.addCleanup(e.cleanup)
        e.user.chmod(0o666)
        with self.assertRaises(BseError) as cm:
            e.settings()
        self.assertEqual(cm.exception.code, "E-CFG-FILE-PERMS")
        e.user.chmod(0o600)
        rules = e.tmp / "pii_rules.user.toml"
        rules.chmod(0o644)
        from bse.privacy.rules import user_rules
        with self.assertRaises(BseError) as cm:
            user_rules(rules)
        self.assertEqual(cm.exception.code, "E-CFG-FILE-PERMS")

    # Verifies PostgreSQL requires sslmode='verify-full' off localhost while permitting disable on localhost.
    def test_postgres_requires_verified_tls_except_localhost(self):
        from bse.settings import load_settings
        e = Env()
        self.addCleanup(e.cleanup)
        dev = e.cfg / "settings" / "dev.toml"
        pg = lambda host, ssl: dev.write_text(dev.read_text(encoding="utf-8").split("[database]")[0] + f'''[database]
driver = "postgres"
host = "{host}"
dbname = "x"
user = "u"
sslmode = "{ssl}"
[files]
inbox = "{e.inbox.as_posix()}"
quarantine = "{e.quarantine.as_posix()}"
after_success = "keep"
[pii]
allow_flag_only = true
''', encoding="utf-8")
        pg("db.example.com", "disable")
        with self.assertRaises(BseError):
            e.settings()
        pg("db.example.com", "require")
        with self.assertRaises(BseError):
            e.settings()
        pg("db.example.com", "verify-full")
        self.assertEqual(e.settings().database["driver"], "postgres")
        pg("localhost", "disable")
        self.assertEqual(e.settings().database["host"], "localhost")

    # Verifies ReDoS-prone nested quantifiers, back-references and oversized user regexes are rejected.
    def test_unsafe_user_regex_rejected(self):  # T-15, SEC-13
        from bse.privacy.rules import user_rules
        for pat in (r"(a+)+$", r"(.*)*x", r"(\w+\s?)+$", r"(a)\1", "x" * 201):
            e = Env(user_regex=[(pat, "flag")])
            self.addCleanup(e.cleanup)
            with self.assertRaises(BseError) as cm:
                user_rules(e.tmp / "pii_rules.user.toml")
            self.assertIn(cm.exception.code, ("E-PII-RULE-UNSAFE", "E-PII-RULE-INVALID"), pat)
        e = Env(user_regex=[(r"REF\s?\d{6,}", "flag")])
        self.addCleanup(e.cleanup)
        self.assertEqual(len(user_rules(e.tmp / "pii_rules.user.toml")), 1)

    # Verifies invalid word-list IDs, short words, unknown categories and uncompilable regexes raise E-PII-RULE-INVALID.
    def test_user_rule_validation(self):
        from bse.privacy.rules import user_rules
        e = Env()
        self.addCleanup(e.cleanup)
        p = e.tmp / "pii_rules.user.toml"
        for body in ('[[word_list]]\nid = "bad id"\nwords = ["abc"]\n',
                     '[[word_list]]\nid = "USR-A"\nwords = ["a"]\n',
                     '[[word_list]]\nid = "USR-A"\ncategory = "NOPE"\nwords = ["abc"]\n',
                     '[[regex]]\nid = "USR-A"\npattern = "["\n'):
            p.write_text("schema_version = 1\n" + body)
            p.chmod(0o600)
            with self.assertRaises(BseError) as cm:
                user_rules(p)
            self.assertEqual(cm.exception.code, "E-PII-RULE-INVALID", body)


class KeyTests(Base):
    # Verifies missing, weak, malformed or identical HMAC/audit keys fail before reading any file or writing runs.
    def test_missing_or_weak_keys_fail_before_any_file_is_read(self):  # T-14, SEC-02
        e = self.make_env()
        e.workbook()
        for env, code in [({"BSE_HMAC_KEY_ID": "kid1", "BSE_AUDIT_KEY": key(2)}, "E-KEY-MISSING"),
                          ({"BSE_HMAC_KEY": key(1), "BSE_AUDIT_KEY": key(2)}, "E-KEY-MISSING"),
                          ({"BSE_HMAC_KEY": "c2hvcnQ", "BSE_HMAC_KEY_ID": "kid1", "BSE_AUDIT_KEY": key(2)}, "E-KEY-WEAK"),
                          ({"BSE_HMAC_KEY": key(1), "BSE_HMAC_KEY_ID": "kid1", "BSE_AUDIT_KEY": key(1)}, "E-KEY-WEAK"),
                          ({"BSE_HMAC_KEY": key(1), "BSE_HMAC_KEY_ID": "BAD ID", "BSE_AUDIT_KEY": key(2)}, "E-KEY-MISSING")]:
            with self.assertRaises(BseError) as cm:
                e.run("statement.xlsx", environ=env)
            self.assertEqual(cm.exception.code, code)
            self.assertTrue((e.inbox / "statement.xlsx").exists())
        self.assertEqual(e.sql("SELECT COUNT(*) FROM extract_run")[0][0], 0)

    # Verifies Keys.__repr__ does not expose raw secret key material.
    def test_keys_repr_hides_material(self):
        k = load_keys({"BSE_HMAC_KEY": key(1), "BSE_HMAC_KEY_ID": "kid1", "BSE_AUDIT_KEY": key(2)})
        self.assertNotIn(key(1), repr(k))

    # Verifies rotating BSE_HMAC_KEY produces a different account_hash for the same statement.
    def test_different_keys_give_different_hashes(self):  # SEC-03
        e1 = self.make_env()
        e1.workbook()
        e1.run("statement.xlsx")
        h1 = e1.sql("SELECT account_hash FROM statement")[0][0]
        e2 = self.make_env()
        e2.environ["BSE_HMAC_KEY"] = key(7)
        e2.workbook()
        e2.run("statement.xlsx")
        self.assertNotEqual(h1, e2.sql("SELECT account_hash FROM statement")[0][0])


class AuditTests(Base):
    def verify(self, e):
        repo = open_repository(e.settings().database)
        try:
            return AuditLogger(repo, load_keys(e.environ).audit_key).verify_chain()
        finally:
            repo.close()

    # Verifies the audit chain validates intact, blocks UPDATE/DELETE via triggers and detects tampering after trigger removal.
    def test_chain_valid_then_detects_tampering(self):  # T-09, AC-10
        e = self.make_env()
        e.workbook()
        e.run("statement.xlsx")
        e.run("statement.xlsx")                                          # second run: DUPLICATE
        self.assertEqual(self.verify(e), (0, 4))
        types = [x[0] for x in e.sql("SELECT event_type FROM audit_event ORDER BY seq")]
        self.assertEqual(types, ["RUN_STARTED", "RUN_COMPLETED", "RUN_STARTED", "RUN_DUPLICATE"])
        con = sqlite3.connect(e.db)
        with self.assertRaises(sqlite3.DatabaseError):                   # append-only trigger
            con.execute("UPDATE audit_event SET event_type = 'X' WHERE seq = 1")
        with self.assertRaises(sqlite3.DatabaseError):
            con.execute("DELETE FROM audit_event WHERE seq = 2")
        con.execute("DROP TRIGGER audit_no_update")                      # an administrator removes the guard
        con.execute("UPDATE audit_event SET detail_json = replace(detail_json, 'COMPLETED', 'FAILED') WHERE seq = 2")
        con.commit()
        con.close()
        self.assertEqual(self.verify(e)[0], 2)

    # Verifies audit chain verification fails at event 1 when checked with a different audit key.
    def test_wrong_audit_key_fails_verification(self):
        e = self.make_env()
        e.workbook()
        e.run("statement.xlsx")
        e.environ["BSE_AUDIT_KEY"] = key(8)
        self.assertEqual(self.verify(e)[0], 1)

    # Verifies audit event details keep only ALLOWED_DETAIL keys and drop unknown/PII fields.
    def test_audit_details_are_allow_listed_and_contain_no_pii(self):  # SEC-09
        e = self.make_env()
        e.workbook(name=f"extrato {HOLDER}.xlsx")
        e.run(f"extrato {HOLDER}.xlsx")
        details = [json.loads(x[0]) for x in e.sql("SELECT detail_json FROM audit_event")]
        from bse.audit import ALLOWED_DETAIL
        for d in details:
            self.assertLessEqual(set(d), ALLOWED_DETAIL)
        blob = json.dumps(details)
        self.assertNotIn("MARIA", blob)
        repo = open_repository(e.settings().database)
        logger = AuditLogger(repo, load_keys(e.environ).audit_key)
        logger.event("RUN_DRY", "r1", {"code": "X", "holder": "SECRET NAME", "note": "SECRET"})
        repo.close()
        last = e.sql("SELECT detail_json FROM audit_event ORDER BY seq DESC LIMIT 1")[0][0]
        self.assertEqual(json.loads(last), {"code": "X"})                # unknown keys dropped

    # Verifies rejected extraction runs record RUN_REJECTED audit events containing only safe error codes.
    def test_rejected_runs_are_audited(self):  # FR-15
        e = self.make_env()
        e.workbook(currency="USD")
        e.run("statement.xlsx")
        types = [x[0] for x in e.sql("SELECT event_type FROM audit_event ORDER BY seq")]
        self.assertEqual(types, ["RUN_STARTED", "RUN_REJECTED"])
        detail = json.loads(e.sql("SELECT detail_json FROM audit_event WHERE event_type='RUN_REJECTED'")[0][0])
        self.assertEqual(detail["code"], "E-CURRENCY-MISMATCH")


class SchemaTests(Base):
    # Verifies running extract against an unmigrated database fails with E-DB-SCHEMA without moving the inbox file.
    def test_unmigrated_database_refused(self):  # E-DB-SCHEMA
        e = Env()
        self.addCleanup(e.cleanup)
        e.workbook()
        with self.assertRaises(BseError) as cm:
            e.run("statement.xlsx")
        self.assertEqual(cm.exception.code, "E-DB-SCHEMA")
        self.assertTrue((e.inbox / "statement.xlsx").exists())

    # Verifies newly created SQLite database files have owner-only permissions on POSIX systems.
    def test_database_file_is_owner_only(self):
        e = self.make_env()
        if os.name != "nt":
            self.assertEqual(e.db.stat().st_mode & 0o077, 0)


class StaticChecks(unittest.TestCase):
    # Verifies business-logic modules never branch on hard-coded environment names (dev/test/staging/prod).
    def test_environment_names_not_used_in_business_logic(self):  # T-16, FR-14
        import re
        allowed = {"settings.py", "cli.py"}
        rx = re.compile(r"""['"](dev|test|staging|prod)['"]""")
        for f in (PROJECT / "src" / "bse").rglob("*.py"):
            if f.name in allowed:
                continue
            self.assertIsNone(rx.search(f.read_text()), f.name)

    # Verifies source modules do not call traceback.print, logging.exception or print key variables.
    def test_no_secret_or_value_printing(self):
        import re
        for f in (PROJECT / "src" / "bse").rglob("*.py"):
            text = f.read_text()
            self.assertNotRegex(text, r"traceback\.print|logging\.exception|print\(.*(_key\b|KEY)", f.name)


class RemainingCoverageTests(Base):
    # Verifies pipeline helper utilities, empty holder rejection, header PII findings, period rejection and error fallbacks.
    def test_pipeline_helpers_and_error_branches(self):
        from bse.pipeline import _after_success, _find_period, _ident, _move_private, _quarantine, _unique_terminal_name
        self.assertEqual(_ident(12345.0), "12345")
        e = self.make_env()
        ctx = e.context()
        self.assertEqual(_find_period([("no period here",)], ctx.profile, ctx.locale), ("", ""))
        _after_success(e.tmp / "nonexistent.xlsx", e.settings(), "r1")
        self.assertEqual(_unique_terminal_name(e.tmp, "x.xlsx", "r1"), "x.xlsx")
        (e.tmp / "x.xlsx").write_bytes(b"x")
        self.assertEqual(_unique_terminal_name(e.tmp, "x.xlsx", "r1"), "x.xlsx.r1")
        src = e.tmp / "src.xlsx"
        src.write_bytes(b"s")
        with mock.patch("pathlib.Path.chmod", side_effect=OSError("no chmod")):
            _move_private(src, e.tmp / "dst", "moved.xlsx")
            _quarantine(e.tmp / "dst" / "moved.xlsx", e.quarantine, "r1", "E-FILE-FORMAT")

        # Empty holder name rejected
        e.workbook(holder="   ")
        self.assertEqual(e.run("statement.xlsx").code, "E-LAYOUT-MISSING-LABEL")

        # Header PII finding in branch_name
        e2 = self.make_env()
        e2.workbook()
        import openpyxl
        wb = openpyxl.load_workbook(e2.inbox / "statement.xlsx")
        wb.active["A2"] = "Balcao joao.teste@example.pt"
        wb.save(e2.inbox / "statement.xlsx")
        r = e2.run("statement.xlsx")
        self.assertEqual(r.status, "COMPLETED")
        self.assertIn(("branch_name",), e2.sql("SELECT DISTINCT field_name FROM pii_finding WHERE field_name='branch_name'"))

        # Period validation in reject mode
        e3 = self.make_env()
        cfg = e3.cfg / "settings" / "base.toml"
        cfg.write_text(cfg.read_text(encoding="utf-8").replace('period    = "warn"', 'period    = "reject"'), encoding="utf-8")
        e3.workbook(txns=[("2026-10-01", "EARLY", -100)])
        self.assertEqual(e3.run("statement.xlsx").code, "E-PERIOD")

        # Quarantine OSError during rejected run is logged without crashing
        e4 = self.make_env()
        e4.workbook(currency="USD")
        with mock.patch("bse.pipeline._quarantine", side_effect=OSError("ro fs")):
            self.assertEqual(e4.run("statement.xlsx").code, "E-CURRENCY-MISMATCH")

        # Internal error where finish() also fails still returns FAILED / E-INTERNAL
        e5 = self.make_env()
        e5.workbook()
        with mock.patch("bse.pipeline.verify_headings", side_effect=RuntimeError("boom")), \
             mock.patch.object(SqliteRepository, "update_run", side_effect=RuntimeError("db down")):
            res = e5.run("statement.xlsx")
            self.assertEqual((res.status, res.code, res.exit_code), ("FAILED", "E-INTERNAL", 1))

    # Verifies current_actor fallback, unknown event type ValueError, rollback on BseError and corrupt audit JSON detection.
    def test_audit_edge_cases(self):
        from bse.audit import current_actor
        with mock.patch("bse.audit.getpass.getuser", side_effect=RuntimeError("no user")):
            self.assertEqual(current_actor(), "unknown")
        e = self.make_env()
        repo = open_repository(e.settings().database)
        self.addCleanup(repo.close)
        logger = AuditLogger(repo, load_keys(e.environ).audit_key)
        with self.assertRaises(ValueError):
            logger.event("NO_SUCH_EVENT", "r1")
        with mock.patch.object(repo, "audit_insert", side_effect=BseError("E-DB-WRITE")):
            with self.assertRaises(BseError):
                logger.event("RUN_DRY", "r1")
        con = sqlite3.connect(e.db)
        con.execute("INSERT INTO audit_event (event_ts,run_id,actor,event_type,detail_json,prev_hash,event_hash) "
                    "VALUES ('2026-01-01T00:00:00Z','r','a','RUN_DRY','{not-json','0','0')")
        con.commit()
        con.close()
        self.assertEqual(logger.verify_chain(), (1, 1))

    # Verifies read_toml, _check_keys, _decode_key, _validate mutations and build_context validation edge cases.
    def test_settings_and_context_validation_edges(self):
        from bse.context import _date_formats_ok, build_context
        from bse.settings import _check_keys, _decode_key, _validate, read_toml
        from bse.errors import BseError
        e = self.make_env()
        # read_toml edges
        self.assertEqual(read_toml(e.tmp / "absent.toml", must_exist=False), {})
        big = e.tmp / "big.toml"
        big.write_bytes(b"a" * 1_048_577)
        with self.assertRaises(BseError) as cm:
            read_toml(big)
        self.assertEqual(cm.exception.code, "E-CFG-FILE-PERMS")
        bad_toml = e.tmp / "bad.toml"
        bad_toml.write_text("[broken", encoding="utf-8")
        with self.assertRaises(BseError) as cm:
            read_toml(bad_toml)
        self.assertEqual(cm.exception.code, "E-CFG-MISSING")
        bad_ver = e.tmp / "badver.toml"
        bad_ver.write_text("schema_version = 2\n", encoding="utf-8")
        with self.assertRaises(BseError) as cm:
            read_toml(bad_ver)
        self.assertEqual(cm.exception.code, "E-CFG-UNKNOWN-KEY")

        with self.assertRaises(BseError) as cm:
            _check_keys({"environment": {"unknown": 1}}, {"environment": frozenset({"name"})}, "base")
        self.assertEqual(cm.exception.code, "E-CFG-UNKNOWN-KEY")

        with self.assertRaises(BseError) as cm:
            _decode_key("!!!not-base64!!!", "BSE_HMAC_KEY")
        self.assertEqual(cm.exception.code, "E-KEY-WEAK")

        def valid_cfg():
            return {
                "environment": {"name": "dev"},
                "database": {"driver": "sqlite", "path": "x.db"},
                "files": {"inbox": "i", "quarantine": "q", "after_success": "keep"},
                "reports": {"directory": "r", "folder": "bse"},
                "watcher": {"poll_seconds": 5},
                "pii": {"action": "redact", "allow_flag_only": True, "seed_min_part_len": 2},
                "logging": {"level": "INFO"},
                "validation": {"reconcile": "warn", "period": "warn"},
                "hashing": {"token_hex_len": 12},
                "limits": {k: 10 for k in ("max_file_bytes", "max_uncompressed_bytes", "max_zip_entries",
                                           "max_compression_ratio", "max_rows", "max_columns",
                                           "max_cell_chars", "max_description_chars")},
            }

        mutations = [
            lambda c: c["environment"].update(name="prod"),
            lambda c: c["database"].update(path=""),
            lambda c: c.update(database={"driver": "postgres", "host": ""}),
            lambda c: c.update(database={"driver": "mysql"}),
            lambda c: c["files"].update(inbox=""),
            lambda c: c["files"].update(after_success="move"),
            lambda c: c["files"].update(after_success="archive"),
            lambda c: c["reports"].update(folder=""),
            lambda c: c["reports"].update(folder="../bad"),
            lambda c: c["pii"].update(action="ignore"),
            lambda c: c["pii"].update(seed_min_part_len=1),
            lambda c: c["logging"].update(level="TRACE"),
            lambda c: c["validation"].update(reconcile="ignore"),
            lambda c: c["hashing"].update(token_hex_len=4),
            lambda c: c["limits"].update(max_rows=0),
        ]
        for mutate in mutations:
            cfg = valid_cfg()
            mutate(cfg)
            with self.assertRaises(BseError):
                _validate(cfg, "dev")

        # load_settings missing source.* and invalid banks.names
        e.user.write_text('schema_version = 1\n[source]\nregion = "PT"\ncurrency = "EUR"\n', encoding="utf-8")
        e.user.chmod(0o600)
        with self.assertRaises(BseError) as cm:
            e.settings()
        self.assertEqual(cm.exception.code, "E-CFG-MISSING")

        e.user.write_text('schema_version = 1\n[source]\nregion = "PT"\ncurrency = "EUR"\nprofile = "pt_montepio_v1"\n'
                          '[banks]\nnames = [""]\n', encoding="utf-8")
        e.user.chmod(0o600)
        with self.assertRaises(BseError) as cm:
            e.settings()
        self.assertEqual(cm.exception.code, "E-CFG-NOT-ALLOWED")

        # context validation edges
        with self.assertRaises(BseError):
            _date_formats_ok(["%d/%m/%y"], True)
        with self.assertRaises(BseError):
            _date_formats_ok(["%m/%d/%Y"], True)
        e2 = self.make_env(currency="12")
        with self.assertRaises(BseError) as cm:
            build_context(e2.settings())
        self.assertEqual(cm.exception.code, "E-CFG-CURRENCY-UNKNOWN")

        e3 = self.make_env(extra_user='[source.overrides]\ndecimal_separator = "."\nthousands_separators = [","]')
        prof = e3.cfg / "profiles" / "pt_montepio_v1.toml"
        prof.write_text(prof.read_text(encoding="utf-8").replace("allow_locale_override = false",
                                                                 "allow_locale_override = true"), encoding="utf-8")
        self.assertEqual(build_context(e3.settings()).locale.decimal_separator, ".")

        prof.write_text(prof.read_text(encoding="utf-8").replace('decimal_separator    = ","',
                                                                 'decimal_separator    = "."'), encoding="utf-8")
        e4 = self.make_env()
        (e4.cfg / "profiles" / "pt_montepio_v1.toml").write_text(prof.read_text(encoding="utf-8"), encoding="utf-8")
        with self.assertRaises(BseError) as cm:
            build_context(e4.settings())
        self.assertEqual(cm.exception.code, "E-CFG-LOCALE-AMBIGUOUS")

        e5 = self.make_env()
        p5 = e5.cfg / "profiles" / "pt_montepio_v1.toml"
        p5.write_text(p5.read_text(encoding="utf-8").replace('row_order  = "asc"',
                                                             'row_order  = "sideways"'), encoding="utf-8")
        with self.assertRaises(BseError) as cm:
            build_context(e5.settings())
        self.assertEqual(cm.exception.code, "E-CFG-PROFILE-MISMATCH")

        e6 = self.make_env()
        r6 = e6.cfg / "regions" / "PT.toml"
        r6.write_text(r6.read_text(encoding="utf-8").replace('code = "PT"', 'code = "ES"'), encoding="utf-8")
        with self.assertRaises(BseError) as cm:
            build_context(e6.settings())
        self.assertEqual(cm.exception.code, "E-CFG-REGION-UNSUPPORTED")

    # Verifies extract_header_block, verify_headings, parse_table numeric cells, desc reconcile and E-UNKNOWN.quarantine.
    def test_parsing_header_table_validation_and_errors(self):
        from datetime import date
        from bse.parsing.header_block import extract_header_block
        from bse.parsing.table import RawTxn, parse_table, verify_headings
        from bse.validation import reconcile
        e = self.make_env()
        ctx = e.context()

        with self.assertRaises(BseError) as cm:
            extract_header_block([["only one row"]], ctx.profile)
        self.assertEqual(cm.exception.code, "E-LAYOUT-MISSING-LABEL")

        rows = [["Balcão", "Extra Label", "Balcão", "Moeda", "Nª Conta"],
                ["L", "x", "L2", "EUR", "1"],
                ["Nome 1º Titular", "Movimentos"],
                ["H", "De 2026-11-15 a 2026-11-24"],
                ["Saldo Contabilístico"], ["10,00"], [], []]
        with self.assertRaises(BseError) as cm:
            extract_header_block(rows, ctx.profile)
        self.assertEqual(cm.exception.code, "E-LAYOUT-HEADER-MISMATCH")

        rows[0][2] = "Other"
        rows[5][0] = ""
        with self.assertRaises(BseError) as cm:
            extract_header_block(rows, ctx.profile)
        self.assertEqual(cm.exception.code, "E-LAYOUT-MISSING-LABEL")

        with self.assertRaises(BseError) as cm:
            verify_headings([["short"]], ctx)
        self.assertEqual(cm.exception.code, "E-LAYOUT-HEADER-MISMATCH")

        header_only = rows[:8] + [HEADINGS]
        with self.assertRaises(BseError) as cm:
            parse_table(header_only, ctx, 200)
        self.assertEqual(cm.exception.code, "E-LAYOUT-NO-DATA")

        txns, numeric = parse_table(header_only + [[date(2026, 11, 16), date(2026, 11, 16), "D", -1.5, 98.5]],
                                    ctx, 200)
        self.assertEqual((len(txns), numeric), (1, 2))

        desc_rows = [RawTxn(1, date(2026, 11, 2), date(2026, 11, 2), "a", -100, 900),
                     RawTxn(2, date(2026, 11, 1), date(2026, 11, 1), "b", 1000, 1000)]
        self.assertEqual(reconcile(desc_rows, "desc"), 0)

        self.assertFalse(BseError("E-UNKNOWN").quarantine)


if __name__ == "__main__":
    unittest.main()
