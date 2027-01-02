import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import openpyxl

from bse import intake
from bse.watcher import _route

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.dirname(__file__))

from helpers import Env, edit_config

from bse.errors import BseError
from bse.pipeline import RunResult
from bse.watcher import watch_inbox

STABLE_SCAN_COUNT = 2  # Number of unchanged scans needed before processing.


class WatcherTests(unittest.TestCase):
    def setUp(self):
        self.env = Env()
        self.addCleanup(self.env.cleanup)
        self.env.migrate()

    # Verifies watcher.poll_seconds defaults to 5, accepts valid overrides and rejects out-of-range values.
    def test_poll_interval_defaults_to_five_seconds_and_environment_can_override(self):
        self.assertEqual(self.env.settings().watcher["poll_seconds"], 5)
        config = self.env.cfg / "settings" / "dev.yaml"
        edit_config(config, lambda d: d.update(watcher={"poll_seconds": 17}))
        self.assertEqual(self.env.settings().watcher["poll_seconds"], 17)
        edit_config(config, lambda d: d.update(watcher={"poll_seconds": 0}))
        with self.assertRaises(BseError) as raised:
            self.env.settings()
        self.assertEqual(raised.exception.code, "E-CFG-NOT-ALLOWED")

    # Verifies the watcher waits for 2 unchanged scans, defers routing and moves DUPLICATE files to Duplicate File.
    def test_only_processes_stable_file_and_routes_no_action_to_processed(self):
        path = self.env.workbook()
        result = RunResult("run-no-action", "DUPLICATE")
        calls = {"sleep": 0}
        with patch("bse.watcher.run_extract", return_value=result) as extract:

            def sleep(_):
                calls["sleep"] += 1
                if calls["sleep"] == 1:
                    path.write_bytes(path.read_bytes() + b"changed")
                elif calls["sleep"] == STABLE_SCAN_COUNT:
                    self.assertFalse(extract.called)
                else:
                    raise KeyboardInterrupt

            with (
                patch("bse.watcher.time.sleep", side_effect=sleep),
                self.assertRaises(KeyboardInterrupt),
            ):
                watch_inbox(self.env.settings(), self.env.context(), environ=self.env.environ)

        extract.assert_called_once()
        self.assertTrue(extract.call_args.kwargs["defer_file_routing"])
        self.assertFalse(path.exists())
        self.assertTrue((self.env.tmp / "Duplicate File" / "statement.xlsx.duplicate").is_file())

    # Verifies REJECTED workbooks are routed to the errors folder with a matching .reason sidecar file.
    def test_failure_is_routed_to_errors_with_reason_code(self):
        self.env.workbook()
        result = RunResult("run-failure", "REJECTED", code="E-FILE-FORMAT")
        with (
            patch("bse.watcher.run_extract", return_value=result),
            patch("bse.watcher.time.sleep", side_effect=[None, KeyboardInterrupt]),
            self.assertRaises(KeyboardInterrupt),
        ):
            watch_inbox(self.env.settings(), self.env.context(), environ=self.env.environ)
        self.assertTrue((next(self.env.errors.glob("statement_*.xlsx.error"))).is_file())
        self.assertEqual(
            (next(self.env.errors.glob("statement_*.xlsx.error.reason")))
            .read_text(encoding="utf-8")
            .strip(),
            "E-FILE-FORMAT",
        )

    # Verifies legacy .xls files are picked up and routed to errors as E-FILE-FORMAT instead of ignored.
    def test_legacy_xls_is_routed_as_a_format_failure(self):
        workbook = self.env.workbook()
        legacy = workbook.with_suffix(".xls")
        workbook.rename(legacy)
        result = RunResult("run-legacy-xls", "REJECTED", code="E-FILE-FORMAT")
        with (
            patch("bse.watcher.run_extract", return_value=result),
            patch("bse.watcher.time.sleep", side_effect=[None, KeyboardInterrupt]),
            self.assertRaises(KeyboardInterrupt),
        ):
            watch_inbox(self.env.settings(), self.env.context(), environ=self.env.environ)
        self.assertTrue((next(self.env.errors.glob("statement_*.xls.error"))).is_file())
        self.assertEqual(
            (next(self.env.errors.glob("statement_*.xls.error.reason")))
            .read_text(encoding="utf-8")
            .strip(),
            "E-FILE-FORMAT",
        )

    # Verifies COMPLETED files are moved to processed keeping their original filename with a .processed suffix.
    def test_processed_file_keeps_original_name(self):
        self.env.workbook()
        result = RunResult("run-completed", "COMPLETED")
        with (
            patch("bse.watcher.run_extract", return_value=result),
            patch("bse.watcher.time.sleep", side_effect=[None, KeyboardInterrupt]),
            self.assertRaises(KeyboardInterrupt),
        ):
            watch_inbox(self.env.settings(), self.env.context(), environ=self.env.environ)
        processed = self.env.tmp / "processed"
        self.assertTrue((processed / "statement.xlsx.processed").is_file())

    # Verifies partial duplicate runs write a .duplicate-rows sidecar listing the skipped row numbers.
    def test_partial_duplicate_file_writes_duplicate_row_report(self):
        self.env.workbook()
        result = RunResult(
            "run-partial", "COMPLETED", duplicate_rows=2, duplicate_row_numbers=[18, 19]
        )
        with (
            patch("bse.watcher.run_extract", return_value=result),
            patch("bse.watcher.time.sleep", side_effect=[None, KeyboardInterrupt]),
            self.assertRaises(KeyboardInterrupt),
        ):
            watch_inbox(self.env.settings(), self.env.context(), environ=self.env.environ)

        processed = self.env.tmp / "processed"
        routed = processed / "statement.xlsx.processed"
        report = processed / "statement.xlsx.processed.duplicate-rows"
        self.assertTrue(routed.is_file())
        self.assertEqual(
            report.read_text(encoding="utf-8").strip(), "Duplicate row numbers: 18, 19"
        )

    # Verifies a filename collision in Duplicate File appends the run_id suffix to avoid overwriting.
    def test_duplicate_folder_collision_uses_run_id_suffix(self):
        self.env.workbook()
        duplicate = self.env.tmp / "Duplicate File"
        duplicate.mkdir(parents=True, exist_ok=True)
        (duplicate / "statement.xlsx.duplicate").write_text("existing", encoding="utf-8")
        result = RunResult("collision-run", "DUPLICATE")
        with (
            patch("bse.watcher.run_extract", return_value=result),
            patch("bse.watcher.time.sleep", side_effect=[None, KeyboardInterrupt]),
            self.assertRaises(KeyboardInterrupt),
        ):
            watch_inbox(self.env.settings(), self.env.context(), environ=self.env.environ)

        self.assertTrue((duplicate / "statement.xlsx.duplicate.collision-run").is_file())

    # Verifies a filename collision in processed appends the run_id suffix to both the workbook and duplicate report.
    def test_processed_collision_gets_suffixed_file_and_duplicate_report(self):
        self.env.workbook()
        processed = self.env.tmp / "processed"
        processed.mkdir(parents=True, exist_ok=True)
        (processed / "statement.xlsx.processed").write_text("existing", encoding="utf-8")
        result = RunResult(
            "processed-collision", "COMPLETED", duplicate_rows=1, duplicate_row_numbers=[18]
        )
        with (
            patch("bse.watcher.run_extract", return_value=result),
            patch("bse.watcher.time.sleep", side_effect=[None, KeyboardInterrupt]),
            self.assertRaises(KeyboardInterrupt),
        ):
            watch_inbox(self.env.settings(), self.env.context(), environ=self.env.environ)

        routed = processed / "statement.xlsx.processed.processed-collision"
        report = processed / "statement.xlsx.processed.processed-collision.duplicate-rows"
        self.assertTrue(routed.is_file())
        self.assertEqual(report.read_text(encoding="utf-8").strip(), "Duplicate row numbers: 18")

    # Verifies watch_inbox refuses a processed/archive folder nested inside the inbox.
    def test_processed_folder_cannot_be_inside_inbox(self):
        settings = self.env.settings()
        settings.files["archive"] = str(self.env.inbox / "processed")
        with self.assertRaises(BseError) as raised:
            watch_inbox(settings, self.env.context(), environ=self.env.environ)
        self.assertEqual(raised.exception.code, "E-CFG-NOT-ALLOWED")

    # Verifies watch_inbox refuses overlapping destination folders (archive nested inside errors).
    def test_destination_folders_must_be_separate(self):
        settings = self.env.settings()
        settings.files["archive"] = str(self.env.errors / "nested")
        with self.assertRaises(BseError) as raised:
            watch_inbox(settings, self.env.context(), environ=self.env.environ)
        self.assertEqual(raised.exception.code, "E-CFG-NOT-ALLOWED")

    # Verifies _route ignores missing paths, rejects non-terminal statuses and wraps OSError as E-FILE-ROUTE.
    def test_route_edge_cases(self):
        missing = self.env.inbox / "gone.xlsx"
        _route(
            missing,
            RunResult("r", "COMPLETED"),
            self.env.tmp / "p",
            self.env.errors,
            self.env.tmp / "d",
        )

        path = self.env.workbook()
        with self.assertRaises(BseError) as raised:
            _route(
                path,
                RunResult("r", "DRY_RUN"),
                self.env.tmp / "p",
                self.env.errors,
                self.env.tmp / "d",
            )
        self.assertEqual(raised.exception.code, "E-INTERNAL")

        with patch("bse.watcher._move_private", side_effect=OSError("disk full")):
            with self.assertRaises(BseError) as raised:
                _route(
                    path,
                    RunResult("r", "COMPLETED"),
                    self.env.tmp / "p",
                    self.env.errors,
                    self.env.tmp / "d",
                )
            self.assertEqual(raised.exception.code, "E-FILE-ROUTE")

    # A wrong workbook in unmatched_items is filed under errors with a reason, both directly and by the watcher.
    def test_bad_update_workbook_is_filed_under_errors(self):

        folder = self.env.inbox / intake.UNMATCHED
        folder.mkdir(parents=True, exist_ok=True)
        bad = folder / "bad.xlsx"
        openpyxl.Workbook().save(bad)
        settings = self.env.settings()
        self.assertEqual(
            "errors",
            intake.handle(settings, bad, intake.UNMATCHED, folder, environ=self.env.environ),
        )
        self.assertFalse(bad.exists())
        self.assertEqual(1, len(list((folder / "errors").glob("bad__*.xlsx"))))

        openpyxl.Workbook().save(folder / "bad2.xlsx")
        with (
            patch("bse.watcher.time.sleep", side_effect=[None, KeyboardInterrupt]),
            self.assertRaises(KeyboardInterrupt),
        ):
            watch_inbox(settings, self.env.context(settings), environ=self.env.environ)
        note = next((folder / "errors").glob("bad2__*.txt")).read_text(encoding="utf-8")
        self.assertIn("status=errors", note)

    # Verifies watch_inbox rejects invalid poll_seconds, handles mkdir/iterdir OSError and skips vanished files.
    def test_watch_inbox_validation_and_os_errors(self):
        settings = self.env.settings()
        ctx = self.env.context(settings)
        for bad_poll in (0, 3601, True, "5"):
            with self.assertRaises(BseError) as raised:
                watch_inbox(settings, ctx, poll_seconds=bad_poll, environ=self.env.environ)
            self.assertEqual(raised.exception.code, "E-CFG-NOT-ALLOWED")

        with patch("pathlib.Path.mkdir", side_effect=OSError("no perms")):
            with self.assertRaises(BseError) as raised:
                watch_inbox(settings, ctx, environ=self.env.environ)
            self.assertEqual(raised.exception.code, "E-FILE-ACCESS")

        with patch("pathlib.Path.iterdir", side_effect=OSError("io error")):
            with self.assertRaises(BseError) as raised:
                watch_inbox(settings, ctx, environ=self.env.environ)
            self.assertEqual(raised.exception.code, "E-FILE-ACCESS")

        path = self.env.workbook()
        real_stat = Path.stat
        calls = {"n": 0}

        def vanished(p, *a, **kw):
            if p == path and kw.get("follow_symlinks", True):
                calls["n"] += 1
                if (
                    calls["n"] >= STABLE_SCAN_COUNT
                ):  # is_file() passes, then stat() raises FileNotFoundError
                    raise FileNotFoundError
            return real_stat(p, *a, **kw)

        with (
            patch("pathlib.Path.stat", autospec=True, side_effect=vanished),
            patch("bse.watcher.time.sleep", side_effect=KeyboardInterrupt),
            self.assertRaises(KeyboardInterrupt),
        ):
            watch_inbox(settings, ctx, environ=self.env.environ)
