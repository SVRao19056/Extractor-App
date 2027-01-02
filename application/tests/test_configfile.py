import contextlib
import io
import tomllib
import unittest
from pathlib import Path

from helpers import PROJECT, Env

from bse import cli
from bse.configfile import find_config, parse_config, toml_to_yaml


class ConfigFileTests(unittest.TestCase):
    def setUp(self):
        self.env = Env()
        self.addCleanup(self.env.cleanup)

    def load(self, text: str) -> dict:
        path = self.env.tmp / "c.yaml"
        path.write_text(text, encoding="utf-8")
        return parse_config(path)

    # Only true and false are booleans; country codes, dates, times and odd numbers stay text.
    def test_yaml_values_keep_their_meaning(self):
        data = self.load(
            "a: NO\nb: yes\nc: 2026-01-01\nd: 1:30\ne: true\nf: 12\ng: '007'\nh: 007\ni: º\n"
        )
        self.assertEqual(
            ["NO", "yes", "2026-01-01", "1:30", True, 12, "007", "007", "º"], list(data.values())
        )

    # Duplicate keys, aliases, object construction and non-mappings are refused.
    def test_unsafe_yaml_is_refused(self):
        for bad in (
            "a: 1\na: 2\n",
            "a: &x [1]\nb: *x\n",
            "a: !!python/name:os.system\n",
            "- 1\n",
            "a: [\n",
        ):
            with self.assertRaises(ValueError, msg=bad):
                self.load(bad)

    # Every configuration file shipped with the application is valid YAML, and none is TOML.
    def test_shipped_files_are_yaml(self):
        files = [
            p
            for d in ("settings", "profiles", "regions", "reference")
            for p in (PROJECT / d).glob("*")
        ]
        self.assertGreaterEqual(len(files), 10)
        for path in files:
            self.assertEqual(".yaml", path.suffix, path.name)
            self.assertTrue(parse_config(path))

    # An older TOML file is still read, and converts to YAML with the same content without overwriting.
    def test_toml_is_still_read_and_converts(self):
        old = self.env.tmp / "old.toml"
        old.write_text('a = "NO"\n[t]\nb = [1, 2]\n', encoding="utf-8")
        self.assertEqual(old, find_config(self.env.tmp, "old"))
        new = toml_to_yaml(old, self.env.tmp / "old.yaml")
        self.assertEqual(tomllib.loads(old.read_text()), parse_config(new))
        self.assertEqual(new, find_config(self.env.tmp, "old"))
        with self.assertRaises(FileExistsError):
            toml_to_yaml(old, new)

    # 'settings convert' converts the settings and the word-rules file they point to.
    def test_convert_command(self):
        rules = self.env.tmp / "r.toml"
        rules.write_text("schema_version = 1\n", encoding="utf-8")
        user = self.env.tmp / "u.toml"
        user.write_text(
            f'schema_version = 1\n[pii]\nrules_file = "{rules.as_posix()}"\n', encoding="utf-8"
        )
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(0, cli.main(["settings", "convert", "--user-settings", str(user)]))
        self.assertEqual(
            Path(parse_config(user.with_suffix(".yaml"))["pii"]["rules_file"]),
            rules.with_suffix(".yaml"),
        )
        self.assertTrue(user.exists() and rules.exists())


if __name__ == "__main__":
    unittest.main()
