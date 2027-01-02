import contextlib
import importlib.util
import io
import subprocess
import tempfile
import unittest
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("release", REPO / "scripts" / "release.py")
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


def row(identifier, status="Merged"):
    return f"| {identifier} | 2026-01-01 | {identifier} summary | User | Claude | {status} | P-1 |"


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@example.test")
        self.git("config", "user.name", "Test")
        self.records(
            [row("FEAT-001"), row("FEAT-002", "Not merged")],
            [row("ENH-001")],
            [row("DEF-001", "Open")],
        )

    def git(self, *args):
        return subprocess.run(
            ["git", "-C", str(self.root), *args], check=True, capture_output=True, text=True
        ).stdout

    def records(self, *tables):
        for (_, name), rows in zip(release.RECORDS, tables, strict=False):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("\n".join(rows) + "\n", encoding="utf-8")
        self.git("add", "docs")
        self.git("commit", "-q", "-m", "records")

    def create(self, environment, day=date(2026, 12, 26)):
        return release.create(self.root, environment, "main", day, push=False)

    def report(self, label):
        return self.git("show", f"{label}:docs/releases/{label}.md")

    # The first release lists everything merged, and open defects, but nothing unmerged.
    def test_first_release(self):
        self.assertEqual("dev-20261226-01", self.create("dev"))
        text = self.report("dev-20261226-01")
        self.assertIn("FEAT-001", text)
        self.assertNotIn("FEAT-002", text)
        self.assertIn("DEF-001", text)
        self.assertEqual("main", self.git("rev-parse", "--abbrev-ref", "HEAD").strip())

    # Later releases list only what became merged since that environment's previous release.
    def test_only_changes_since_the_last_release_of_that_environment(self):
        self.create("dev")
        self.records([row("FEAT-001"), row("FEAT-002")], [row("ENH-001")], [row("DEF-001")])
        self.assertEqual("dev-20261226-02", self.create("dev"))
        text = self.report("dev-20261226-02")
        self.assertIn("Changes since `dev-20261226-01`", text)
        self.assertIn("FEAT-002", text)
        self.assertIn("DEF-001", text)
        self.assertNotIn("FEAT-001", text)
        self.assertEqual("test-20261226-01", self.create("test"))
        self.assertIn("FEAT-001", self.report("test-20261226-01"))

    # The increment restarts each day.
    def test_increment_restarts_on_a_new_day(self):
        self.create("prod")
        self.assertEqual("prod-20261227-01", self.create("prod", date(2026, 12, 27)))

    # Duplicate IDs stop the release before any branch is made.
    def test_duplicate_ids_are_refused(self):
        self.records([row("FEAT-001"), row("FEAT-001")], [], [])
        with self.assertRaises(release.ReleaseError):
            self.create("dev")
        self.assertEqual("", self.git("branch", "--list", "dev-*").strip())

    # A row with a missing column or unknown status is reported, not silently dropped.
    def test_malformed_rows_are_refused(self):
        for bad in ("| FEAT-009 | only | three |", row("FEAT-009", "Done")):
            with self.assertRaises(release.ReleaseError):
                release.parse(bad)

    # The command previews without creating anything.
    def test_report_command_changes_nothing(self):
        self.git("update-ref", "refs/remotes/origin/main", "main")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(0, release.main(["report", "dev"], root=self.root))
        self.assertIn("first dev release", out.getvalue())
        self.assertEqual("", self.git("branch", "--list", "dev-*").strip())

    # The records in this repository can be collated.
    def test_repository_records_are_valid(self):
        items, seen = [], set()
        for _, name in release.RECORDS:
            items += release.parse((REPO / name).read_text(encoding="utf-8"))
        for item in items:
            self.assertNotIn(item["id"], seen)
            seen.add(item["id"])
        self.assertGreater(len(items), 20)


if __name__ == "__main__":
    unittest.main()
