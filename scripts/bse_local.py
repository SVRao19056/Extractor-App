#!/usr/bin/env python3
"""One-line, shell-independent commands (PowerShell, cmd, bash). Run from the repository root.

  python scripts/bse_local.py test              run the unit tests
  python scripts/bse_local.py integration       run the integration and browser tests
  python scripts/bse_local.py <bse arguments>   run bse with the keys from dev.env loaded
"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "application" / "src"


def read_env_file(path: Path) -> dict:
    """Parse the 'export NAME=value' lines written by 'bse keys init'."""
    values = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip().removeprefix("export ")
        name, separator, value = line.partition("=")
        if separator and name.startswith("BSE_"):
            values[name] = value.strip().strip("\"'")
    return values


def main(argv: list[str]) -> int:
    if argv[:1] in (["test"], ["integration"]):
        folder = "tests" if argv[0] == "test" else "integration_tests"
        env = {k: v for k, v in os.environ.items() if not k.startswith("BSE_")}
        env["PYTHONPATH"] = str(SRC)
        return subprocess.call([sys.executable, "-m", "unittest", "discover", "-v" if folder != "tests" else "-b", "-s", folder],
                               cwd=ROOT / "application", env=env, stdin=subprocess.DEVNULL)
    key_file = Path(os.path.expanduser(os.environ.get("BSE_KEY_DIR", "~/.config/bse"))) / "dev.env"
    if key_file.is_file():
        for name, value in read_env_file(key_file).items():
            os.environ.setdefault(name, value)
    sys.path.insert(0, str(SRC))
    from bse.cli import main as bse_main
    return bse_main(argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
