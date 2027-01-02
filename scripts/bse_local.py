#!/usr/bin/env python3
"""One-line, shell-independent commands (PowerShell, cmd, bash). Run from the repository root.

python scripts/bse_local.py test              run the unit and memory regression tests
python scripts/bse_local.py integration       run the integration and browser tests
python scripts/bse_local.py lint              run Ruff memory-safety checks (SIM115, B006, B019, PLW0603, ASYNC)
python scripts/bse_local.py memray            profile unit tests with Memray (Linux/macOS; falls back on Windows)
python scripts/bse_local.py <bse arguments>   run bse with the keys from dev.env loaded
"""

import importlib
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "application" / "src"
sys.path.insert(0, str(SRC))
bse_main = importlib.import_module("bse.cli").main


def read_env_file(path: Path) -> dict:
    """Parse the 'export NAME=value' lines written by 'bse keys init'."""
    values = {}
    for raw_line in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip().removeprefix("export ")
        name, separator, value = line.partition("=")
        if separator and name.startswith("BSE_"):
            values[name] = value.strip().strip("\"'")
    return values


def main(argv: list[str]) -> int:
    """Dispatch local developer commands (test, integration, lint, memray) or invoke the bse CLI."""
    if argv[:1] in (["test"], ["integration"]):
        folder = "tests" if argv[0] == "test" else "integration_tests"
        env = {k: v for k, v in os.environ.items() if not k.startswith("BSE_")}
        env["PYTHONPATH"] = str(SRC)
        return subprocess.call(
            [
                sys.executable,
                "-m",
                "unittest",
                "discover",
                "-v" if folder != "tests" else "-b",
                "-s",
                folder,
            ],
            cwd=ROOT / "application",
            env=env,
            stdin=subprocess.DEVNULL,
        )

    if argv[:1] == ["lint"]:
        return subprocess.call(
            [
                sys.executable,
                "-m",
                "ruff",
                "check",
                "--select",
                "SIM115,B006,B019,PLW0603,ASYNC",
                ".",
            ],
            cwd=ROOT,
        )

    if argv[:1] == ["memray"]:
        if sys.platform == "win32":
            print(
                "Memray is only supported on Linux and macOS. Running standard tracemalloc tests..."
            )
            return main(["test"])
        env = {k: v for k, v in os.environ.items() if not k.startswith("BSE_")}
        env["PYTHONPATH"] = str(SRC)
        diag_dir = ROOT / "memory-diagnostics"
        diag_dir.mkdir(parents=True, exist_ok=True)
        bin_path = diag_dir / "profile.bin"
        html_path = diag_dir / "flamegraph.html"
        rc = subprocess.call(
            [
                sys.executable,
                "-m",
                "memray",
                "run",
                "-f",
                "-o",
                str(bin_path),
                "-m",
                "unittest",
                "discover",
                "-b",
                "-s",
                "tests",
            ],
            cwd=ROOT / "application",
            env=env,
        )
        if bin_path.is_file():
            subprocess.call(
                [
                    sys.executable,
                    "-m",
                    "memray",
                    "flamegraph",
                    "-f",
                    "-o",
                    str(html_path),
                    str(bin_path),
                ]
            )
        return rc

    key_file = (
        Path(os.path.expanduser(os.environ.get("BSE_KEY_DIR", "~/.config/bse")))
        / "dev.env"
    )
    if key_file.is_file():
        for name, value in read_env_file(key_file).items():
            os.environ.setdefault(name, value)
    return bse_main(argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
