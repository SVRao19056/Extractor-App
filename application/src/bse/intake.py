"""Update spreadsheets dropped in the inbox: check, apply, then file as processed, errors or quarantine."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from . import budget_updates, history
from .backup import backup_database
from .context import build_context
from .errors import BseError
from .mapping import build_scanner, import_corrections
from .persistence import open_repository
from .reader import check_file, sha256_file

UNMATCHED, BUDGET = "unmatched_items", "budget_updates"
KINDS = (UNMATCHED, BUDGET)
STATES = ("processed", "errors", "quarantine")


def prepare(inbox: Path) -> None:
    for kind in KINDS:
        for state in STATES:
            (inbox / kind / state).mkdir(mode=0o700, parents=True, exist_ok=True)


def _file_away(path: Path, root: Path, state: str, report: str) -> Path:
    """Move to root/state under a unique name, with a text file saying what happened."""
    folder = root / state
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    stem = f"{path.stem}__{datetime.now():%Y%m%d-%H%M%S-%f}"
    target = folder / f"{stem}{path.suffix.lower()}"
    path.rename(target)
    target.chmod(0o600)
    note = folder / f"{stem}.txt"
    note.write_text(report + "\n", encoding="utf-8")
    note.chmod(0o600)
    return target


def handle(settings, path: Path, kind: str, root: Path, *, environ=None) -> str:
    """Process one spreadsheet from the folder 'root'. Returns the state it was filed under.

    quarantine: the file is not safe to open. errors: it can be read but cannot be applied.
    A failed database backup raises and leaves the file where it is.
    """

    def done(state: str, detail: str) -> str:
        _file_away(path, root, state, f"status={state} {detail}")
        print(f"status={state.upper()} file={path.name} {detail}")
        return state

    try:
        check_file(path, settings.limits)
    except BseError as exc:
        return done("quarantine", f"code={exc.code} detail={exc.detail}")
    digest = sha256_file(path)
    if any(sha256_file(old) == digest for old in (root / "processed").glob("*.xlsx")):
        return done("errors", "code=E-BUDGET-UPDATE detail=this exact file was already applied")
    backup_database(settings.database, "update")
    repo = open_repository(settings.database, environ)
    try:
        repo.check_schema()
        context = build_context(settings)
        if kind == UNMATCHED:
            counts = import_corrections(repo, path, build_scanner(settings, context, environ))
        else:
            history.record(repo, "before-update")
            counts = budget_updates.apply_workbook(repo, path, context.currency.code)
            history.record(repo, "budget-update")
    except BseError as exc:
        return done("errors", f"code={exc.code} detail={exc.detail}")
    finally:
        repo.close()
    return done("processed", " ".join(f"{k}={v}" for k, v in counts.items()))
