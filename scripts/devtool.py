#!/usr/bin/env python3
"""Local developer tool for Extraction App. Cross-platform: python scripts/devtool.py <command>

Commands: setup, test, check, smoke, init, bse, reset. Use synthetic files only.
Keys are never printed. The tool reads them from ~/.config/bse/dev.env (created by `init`) into the child process only.
"""

from __future__ import annotations

import argparse
import importlib
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "application"
KEY_DIR = Path(os.path.expanduser(os.environ.get("BSE_KEY_DIR", "~/.config/bse")))
sys.path[:0] = [str(APP / "src"), str(APP / "tests")]
helpers = importlib.import_module("helpers")
ACCOUNT = helpers.ACCOUNT
HOLDER = helpers.HOLDER
TXNS = helpers.TXNS
make_workbook = helpers.make_workbook


def base_env(home: Path | None = None) -> dict:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(APP / "src") + os.pathsep + env.get("PYTHONPATH", "")
    if home is not None:  # isolate a run in a throw-away home folder
        env["HOME"] = env["USERPROFILE"] = str(home)
        env["BSE_KEY_DIR"] = str(home / "keys")
    return env


def load_dev_env(env: dict, key_dir: Path) -> bool:
    """Read `export NAME=value` lines from dev.env into env. Returns False when the file is missing."""
    path = key_dir / "dev.env"
    if not path.is_file():
        return False
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if line.startswith("export ") and "=" in line:
            name, _, value = line[7:].partition("=")
            env[name.strip()] = value.strip()
    return True


def run(
    cmd: list, env: dict | None = None, cwd: Path | None = None, quiet: bool = False
) -> int:
    if not quiet:
        print("+", " ".join(str(c) for c in cmd), flush=True)
    return subprocess.call([str(c) for c in cmd], env=env or base_env(), cwd=cwd)


def bse(args: list, env: dict) -> int:
    return run([sys.executable, "-m", "bse", *args], env=env)


def need(code: int, what: str) -> None:
    if code != 0:
        sys.exit(f"FAILED: {what} (exit {code})")


def cmd_test(a) -> int:
    cmd = [
        sys.executable,
        "-X",
        "tracemalloc=10",
        "-m",
        "unittest",
        "discover",
        "-s",
        str(APP / "tests"),
        *(["-v"] if a.verbose else []),
    ]
    print("+", " ".join(cmd), flush=True)
    stderr_lines: list[str] = []
    with subprocess.Popen(
        cmd, env=base_env(), stderr=subprocess.PIPE, text=True
    ) as proc:  # closes the pipe
        assert proc.stderr is not None
        for line in proc.stderr:
            sys.stderr.write(line)
            stderr_lines.append(line)
    code = proc.returncode
    if any("ResourceWarning" in line for line in stderr_lines):
        print("\nFAILED: ResourceWarning detected during test run.", file=sys.stderr)
        return 1
    return code


def cmd_check(a) -> int:
    code = run([sys.executable, "-m", "compileall", "-q", APP / "src"])
    code |= run(
        [
            sys.executable,
            "-m",
            "ruff",
            "check",
            "--config",
            str(APP / "pyproject.toml"),
            str(APP),
            str(ROOT / "scripts"),
        ],
        env=base_env(),
    )
    code |= cmd_test(argparse.Namespace(verbose=False))
    for tool, args in (
        ("bandit", ["bandit", "-q", "-r", str(APP / "src")]),
        ("pip-audit", ["pip-audit", "--strict"]),
    ):
        if shutil.which(tool):
            code |= run(args, env=base_env())
        else:
            print(
                f"(skipped {tool}: not installed; install it for the release checks listed in docs/design/05_software_versions.md)"
            )
    return 1 if code else 0

    code = run([sys.executable, "-m", "compileall", "-q", APP / "src"])
    code |= cmd_test(argparse.Namespace(verbose=False))
    for tool, args in (
        ("bandit", ["bandit", "-q", "-r", str(APP / "src")]),
        ("pip-audit", ["pip-audit", "--strict"]),
    ):
        if shutil.which(tool):
            code |= run(args, env=base_env())
        else:
            print(
                f"(skipped {tool}: not installed; install it for the release checks listed in docs/design/05_software_versions.md)"
            )
    return 1 if code else 0


def cmd_setup(a) -> int:
    venv = ROOT / ".venv"
    need(run([sys.executable, "-m", "venv", venv]), "create virtual environment")
    py = (
        venv
        / ("Scripts" if os.name == "nt" else "bin")
        / ("python.exe" if os.name == "nt" else "python")
    )
    need(run([py, "-m", "pip", "install", "--upgrade", "pip"]), "upgrade pip")
    need(
        run([py, "-m", "pip", "install", "-e", APP]),
        "install the package (needs network)",
    )
    activate = (
        ".venv\\Scripts\\activate" if os.name == "nt" else "source .venv/bin/activate"
    )  # no backslash inside an f-string: Python 3.11
    print("\nActivate with: " + activate)
    return 0


def write_user_settings(path: Path) -> None:
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(APP / "user" / "user_settings.yaml.example", path)
    text = path.read_text(encoding="utf-8")
    # the example points at a PII word list that does not exist yet: leave it out until the developer creates one
    path.write_text(
        "\n".join(
            line
            for line in text.splitlines()
            if not line.strip().startswith("rules_file")
        )
        + "\n",
        encoding="utf-8",
    )
    if os.name != "nt":
        path.chmod(0o600)


def cmd_init(a) -> int:
    env = base_env()
    if not (KEY_DIR / "dev.env").is_file():
        need(bse(["keys", "init", "--env", "dev"], env), "create dev keys")
    load_dev_env(env, KEY_DIR)
    write_user_settings(Path(os.path.expanduser("~/.config/bse/user_settings.toml")))
    need(bse(["settings", "validate"], env), "validate settings")
    need(bse(["db", "migrate"], env), "apply migrations")
    inbox = Path(os.path.expanduser("~/bse/inbox"))
    inbox.mkdir(parents=True, exist_ok=True)
    print(
        f"\nDev environment ready. Put a SYNTHETIC statement in {inbox} and run:\n"
        f"  python scripts/devtool.py bse extract <file>.xlsx --dry-run"
    )
    return 0


def cmd_bse(a) -> int:
    env = base_env()
    if not load_dev_env(env, KEY_DIR):
        sys.exit("No dev keys found. Run: python scripts/devtool.py init")
    env.setdefault("BSE_ENV", "dev")
    return bse(a.args, env)


def cmd_reset(a) -> int:
    db = Path(os.path.expanduser("~/.local/share/bse/dev.sqlite3"))
    if not a.yes:
        sys.exit(f"This deletes {db}. Re-run with --yes to confirm.")
    if db.exists():
        db.unlink()
        print(f"deleted {db}")
    else:
        print("nothing to delete")
    return 0


def cmd_smoke(a) -> int:
    """Isolated end-to-end run in a temporary home folder: keys, settings, migration, extract, duplicate, audit."""
    home = Path(tempfile.mkdtemp(prefix="extraction_app_smoke_"))
    env = base_env(home)
    try:
        need(bse(["keys", "init", "--env", "dev"], env), "create keys")
        load_dev_env(env, home / "keys")
        write_user_settings(home / ".config" / "bse" / "user_settings.yaml")
        (home / "bse" / "inbox").mkdir(parents=True)
        make_workbook(home / "bse" / "inbox" / "synthetic.xlsx")
        steps = [
            (["settings", "validate"], 0),
            (["db", "migrate"], 0),
            (["extract", "synthetic.xlsx", "--dry-run"], 0),
            (["extract", "synthetic.xlsx"], 0),
            (["extract", "synthetic.xlsx"], 0),
            (["audit", "verify"], 0),
        ]
        for args, want in steps:
            need(bse(args, env) - want, " ".join(args))
        db = home / ".local" / "share" / "bse" / "dev.sqlite3"
        with closing(sqlite3.connect(db)) as con:
            counts = {
                t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                for t in (
                    "statement",
                    "statement_transaction",
                    "pii_finding",
                    "audit_event",
                )
            }
            statuses = [
                r[0]
                for r in con.execute("SELECT status FROM extract_run ORDER BY rowid")
            ]
        data = db.read_bytes()
        leaks = [
            n
            for n in (
                HOLDER,
                ACCOUNT,
                ACCOUNT.replace(" ", ""),
                "123456789",
                "joao.teste",
            )
            if n.encode() in data
        ]
        print("\n--- smoke result ---")
        print("rows:", counts, "| runs:", statuses)
        ok = (
            counts["statement"] == 1
            and counts["statement_transaction"] == len(TXNS)
            and statuses == ["COMPLETED", "DUPLICATE"]
            and not leaks
        )
        print(
            "plaintext identifiers in database file:",
            "NONE" if not leaks else f"FOUND {len(leaks)} (FAIL)",
        )
        print("SMOKE TEST", "PASSED" if ok else "FAILED")
        return 0 if ok else 1
    finally:
        if a.keep:
            print(f"kept: {home}")
        else:
            shutil.rmtree(home, ignore_errors=True)


def main() -> int:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = p.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("test", help="run the unit and end-to-end tests")
    t.add_argument("-v", "--verbose", action="store_true")
    t.set_defaults(fn=cmd_test)
    sub.add_parser(
        "check", help="compile check, tests, bandit and pip-audit when installed"
    ).set_defaults(fn=cmd_check)
    sub.add_parser(
        "setup", help="create .venv and install the package (needs network)"
    ).set_defaults(fn=cmd_setup)
    sub.add_parser("init", help="dev keys, user settings, migration").set_defaults(
        fn=cmd_init
    )
    b = sub.add_parser("bse", help="run the bse CLI with dev keys loaded")
    b.add_argument("args", nargs=argparse.REMAINDER)
    b.set_defaults(fn=cmd_bse)
    r = sub.add_parser("reset", help="delete the dev database")
    r.add_argument("--yes", action="store_true")
    r.set_defaults(fn=cmd_reset)
    s = sub.add_parser(
        "smoke", help="isolated end-to-end run with a synthetic statement"
    )
    s.add_argument("--keep", action="store_true")
    s.set_defaults(fn=cmd_smoke)
    a = p.parse_args()
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
