#!/usr/bin/env python3
"""Label a release (<environment>-<YYYYMMDD>-<NN> branch) and collate its report. See docs/releases/README.md."""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

ENVIRONMENTS = ("dev", "test", "staging", "prod")
RECORDS = (
    ("New features", "docs/features/README.md"),
    ("Enhancements", "docs/enhancements/README.md"),
    ("Defects fixed", "docs/defects/README.md"),
)
ROW = re.compile(r"^\| ((?:FEAT|ENH|DEF)-\d{3,}) \|(.*)\|\s*$")
COLUMNS = ("id", "date", "summary", "by", "done_by", "status", "ref")


class ReleaseError(Exception):
    pass


def git(root: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(root), *args],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if done.returncode:
        raise ReleaseError(f"git {' '.join(args)} failed: {done.stderr.strip()}")
    return done.stdout


def parse(text: str) -> list[dict]:
    items = []
    for line in text.splitlines():
        match = ROW.match(line)
        if not match:
            continue
        cells = [match.group(1), *(c.strip() for c in match.group(2).split("|"))]
        if len(cells) != len(COLUMNS) or cells[5] not in (
            "Merged",
            "Not merged",
            "Open",
        ):
            raise ReleaseError(
                f"{cells[0]}: expected {len(COLUMNS)} columns and a status Merged, Not merged or Open"
            )
        items.append(dict(zip(COLUMNS, cells, strict=False)))
    return items


def records_at(root: Path, ref: str, missing_ok: bool = False) -> dict[str, list[dict]]:
    found, seen = {}, set()
    for title, path in RECORDS:
        try:
            text = git(root, "show", f"{ref}:{path}")
        except ReleaseError:
            if not missing_ok:
                raise
            text = ""
        found[title] = parse(text)
        for item in found[title]:
            if item["id"] in seen:
                raise ReleaseError(f"duplicate ID {item['id']}")
            seen.add(item["id"])
    return found


def releases(root: Path, environment: str) -> list[tuple[str, int, str]]:
    """(date, increment, ref) of this environment's release branches, local and remote, oldest first."""
    pattern = re.compile(rf"^(?:origin/)?{environment}-(\d{{8}})-(\d{{2,}})$")
    found = {}
    for ref in git(
        root,
        "for-each-ref",
        "--format=%(refname:short)",
        "refs/heads",
        "refs/remotes/origin",
    ).split():
        match = pattern.match(ref)
        if match:
            found[(match.group(1), int(match.group(2)))] = ref
    return [(day, number, ref) for (day, number), ref in sorted(found.items())]


def build(root: Path, environment: str, source: str, today: date) -> tuple[str, str]:
    """(new label, report text) for releasing 'source' to the environment."""
    earlier = releases(root, environment)
    day = today.strftime("%Y%m%d")
    number = 1 + max((n for d, n, _ in earlier if d == day), default=0)
    label = f"{environment}-{day}-{number:02d}"
    now = records_at(root, source)
    previous = earlier[-1][2] if earlier else None
    before = records_at(root, previous, missing_ok=True) if previous else {}
    shipped = {
        i["id"] for items in before.values() for i in items if i["status"] == "Merged"
    }
    commit = git(root, "rev-parse", "--short", f"{source}^{{commit}}").strip()
    lines = [
        f"# Release {label}",
        "",
        f"Commit `{commit}`. Changes since "
        + (
            f"`{previous.removeprefix('origin/')}`."
            if previous
            else f"the start (first {environment} release)."
        ),
        "",
    ]

    def section(title, items):
        lines.extend([f"## {title}", ""])
        if not items:
            lines.extend(["None.", ""])
            return
        lines.extend(
            [
                "| ID | Date | Summary | Proposed or reported by | Implemented or fixed by | Ref |",
                "|---|---|---|---|---|---|",
            ]
        )
        lines.extend(
            f"| {i['id']} | {i['date']} | {i['summary']} | {i['by']} | {i['done_by']} | {i['ref']} |"
            for i in items
        )
        lines.append("")

    for title, _ in RECORDS:
        section(
            title,
            [
                i
                for i in now[title]
                if i["status"] == "Merged" and i["id"] not in shipped
            ],
        )
    section(
        "Known open defects",
        [i for items in now.values() for i in items if i["status"] == "Open"],
    )
    return label, "\n".join(lines)


def create(root: Path, environment: str, source: str, today: date, push: bool) -> str:
    if git(root, "status", "--porcelain", "--untracked-files=no").strip():
        raise ReleaseError("commit or set aside your changes first")
    label, report = build(root, environment, source, today)
    started_on = git(root, "rev-parse", "--abbrev-ref", "HEAD").strip()
    git(root, "switch", "--no-track", "-c", label, source)
    try:
        path = root / "docs" / "releases" / f"{label}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(report, encoding="utf-8", newline="\n")
        git(root, "add", str(path))
        git(root, "commit", "-m", f"Release {label}")
    finally:
        git(root, "switch", started_on)
    if push:
        git(root, "push", "-u", "origin", label)
    return label


def main(argv: list[str] | None = None, root: Path | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("report", "create"))
    parser.add_argument("environment", choices=ENVIRONMENTS)
    parser.add_argument(
        "--source", default="origin/main", help="what to release (default: origin/main)"
    )
    parser.add_argument("--push", action="store_true")
    args = parser.parse_args(argv)
    root = root or Path(__file__).resolve().parents[1]
    try:
        if git(root, "remote").strip():
            git(
                root, "fetch", "--quiet", "origin"
            )  # so that labels and history are current
        source = args.source
        try:
            git(root, "rev-parse", "--verify", "--quiet", f"{source}^{{commit}}")
        except ReleaseError:
            source = f"origin/{source}"  # a release that exists only on GitHub
        if args.action == "report":
            print(build(root, args.environment, source, date.today())[1])
        else:
            label = create(root, args.environment, source, date.today(), args.push)
            print(
                f"release created: {label}"
                + (" and pushed" if args.push else " (not pushed)")
            )
        return 0
    except ReleaseError as error:
        print(f"release failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
