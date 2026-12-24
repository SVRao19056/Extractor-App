import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.dirname(__file__))

from bse.errors import BseError
from bse.pipeline import RunResult
from bse.watcher import watch_inbox
from helpers import Env


class WatcherTests(unittest.TestCase):
    def setUp(self):
        self.env = Env()
        self.addCleanup(self.env.cleanup)
        self.env.migrate()

    def test_poll_interval_defaults_to_five_seconds_and_environment_can_override(self):
        self.assertEqual(self.env.settings().watcher["poll_seconds"], 5)
        config = self.env.cfg / "settings" / "dev.toml"
        config.write_text(config.read_text(encoding="utf-8") + "\n[watcher]\npoll_seconds = 17\n", encoding="utf-8")
        self.assertEqual(self.env.settings().watcher["poll_seconds"], 17)
        config.write_text(config.read_text(encoding="utf-8").replace("poll_seconds = 17", "poll_seconds = 0"),
                          encoding="utf-8")
        with self.assertRaises(BseError) as raised:
            self.env.settings()
        self.assertEqual(raised.exception.code, "E-CFG-NOT-ALLOWED")

    def test_only_processes_stable_file_and_routes_no_action_to_processed(self):
        path = self.env.workbook()
        result = RunResult("run-no-action", "DUPLICATE")
        calls = {"sleep": 0}
        with patch("bse.watcher.run_extract", return_value=result) as extract:
            def sleep(_):
                calls["sleep"] += 1
                if calls["sleep"] == 1:
                    path.write_bytes(path.read_bytes() + b"changed")
                elif calls["sleep"] == 2:
                    self.assertFalse(extract.called)
                else:
                    raise KeyboardInterrupt

            with patch("bse.watcher.time.sleep", side_effect=sleep):
                with self.assertRaises(KeyboardInterrupt):
                    watch_inbox(self.env.settings(), self.env.context(), environ=self.env.environ)

        extract.assert_called_once()
        self.assertTrue(extract.call_args.kwargs["defer_file_routing"])
        self.assertFalse(path.exists())
        self.assertTrue((self.env.tmp / "Duplicate File" / "statement.xlsx.duplicate").is_file())

    def test_failure_is_routed_to_errors_with_reason_code(self):
        self.env.workbook()
        result = RunResult("run-failure", "REJECTED", code="E-FILE-FORMAT")
        with patch("bse.watcher.run_extract", return_value=result), \
             patch("bse.watcher.time.sleep", side_effect=[None, KeyboardInterrupt]):
            with self.assertRaises(KeyboardInterrupt):
                watch_inbox(self.env.settings(), self.env.context(), environ=self.env.environ)
        self.assertTrue((next(self.env.errors.glob("statement_*.xlsx.error"))).is_file())
        self.assertEqual((next(self.env.errors.glob("statement_*.xlsx.error.reason"))).read_text(encoding="utf-8").strip(),
                         "E-FILE-FORMAT")

    def test_legacy_xls_is_routed_as_a_format_failure(self):
        workbook = self.env.workbook()
        legacy = workbook.with_suffix(".xls")
        workbook.rename(legacy)
        result = RunResult("run-legacy-xls", "REJECTED", code="E-FILE-FORMAT")
        with patch("bse.watcher.run_extract", return_value=result), \
             patch("bse.watcher.time.sleep", side_effect=[None, KeyboardInterrupt]):
            with self.assertRaises(KeyboardInterrupt):
                watch_inbox(self.env.settings(), self.env.context(), environ=self.env.environ)
        self.assertTrue((next(self.env.errors.glob("statement_*.xls.error"))).is_file())
        self.assertEqual((next(self.env.errors.glob("statement_*.xls.error.reason"))).read_text(encoding="utf-8").strip(),
                         "E-FILE-FORMAT")

    def test_processed_file_keeps_original_name(self):
        path = self.env.workbook()
        result = RunResult("run-completed", "COMPLETED")
        with patch("bse.watcher.run_extract", return_value=result), \
             patch("bse.watcher.time.sleep", side_effect=[None, KeyboardInterrupt]):
            with self.assertRaises(KeyboardInterrupt):
                watch_inbox(self.env.settings(), self.env.context(), environ=self.env.environ)
        processed = self.env.tmp / "processed"
        self.assertTrue((processed / "statement.xlsx.processed").is_file())

    def test_partial_duplicate_file_writes_duplicate_row_report(self):
        path = self.env.workbook()
        result = RunResult("run-partial", "COMPLETED", duplicate_rows=2,
                           duplicate_row_numbers=[18, 19])
        with patch("bse.watcher.run_extract", return_value=result), \
             patch("bse.watcher.time.sleep", side_effect=[None, KeyboardInterrupt]):
            with self.assertRaises(KeyboardInterrupt):
                watch_inbox(self.env.settings(), self.env.context(), environ=self.env.environ)

        processed = self.env.tmp / "processed"
        routed = processed / "statement.xlsx.processed"
        report = processed / "statement.xlsx.processed.duplicate-rows"
        self.assertTrue(routed.is_file())
        self.assertEqual(report.read_text(encoding="utf-8").strip(),
                         "Duplicate row numbers: 18, 19")

    def test_duplicate_folder_collision_uses_run_id_suffix(self):
        path = self.env.workbook()
        duplicate = self.env.tmp / "Duplicate File"
        duplicate.mkdir(parents=True, exist_ok=True)
        (duplicate / "statement.xlsx.duplicate").write_text("existing", encoding="utf-8")
        result = RunResult("collision-run", "DUPLICATE")
        with patch("bse.watcher.run_extract", return_value=result), \
             patch("bse.watcher.time.sleep", side_effect=[None, KeyboardInterrupt]):
            with self.assertRaises(KeyboardInterrupt):
                watch_inbox(self.env.settings(), self.env.context(), environ=self.env.environ)

        self.assertTrue((duplicate / "statement.xlsx.duplicate.collision-run").is_file())

    def test_processed_collision_gets_suffixed_file_and_duplicate_report(self):
        path = self.env.workbook()
        processed = self.env.tmp / "processed"
        processed.mkdir(parents=True, exist_ok=True)
        (processed / "statement.xlsx.processed").write_text("existing", encoding="utf-8")
        result = RunResult("processed-collision", "COMPLETED", duplicate_rows=1,
                           duplicate_row_numbers=[18])
        with patch("bse.watcher.run_extract", return_value=result), \
             patch("bse.watcher.time.sleep", side_effect=[None, KeyboardInterrupt]):
            with self.assertRaises(KeyboardInterrupt):
                watch_inbox(self.env.settings(), self.env.context(), environ=self.env.environ)

        routed = processed / "statement.xlsx.processed.processed-collision"
        report = processed / "statement.xlsx.processed.processed-collision.duplicate-rows"
        self.assertTrue(routed.is_file())
        self.assertEqual(report.read_text(encoding="utf-8").strip(),
                         "Duplicate row numbers: 18")

    def test_processed_folder_cannot_be_inside_inbox(self):
        settings = self.env.settings()
        settings.files["archive"] = str(self.env.inbox / "processed")
        with self.assertRaises(BseError) as raised:
            watch_inbox(settings, self.env.context(), environ=self.env.environ)
        self.assertEqual(raised.exception.code, "E-CFG-NOT-ALLOWED")
