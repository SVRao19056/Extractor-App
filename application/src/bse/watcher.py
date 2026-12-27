"""Foreground inbox polling with stability checks and terminal file routing."""
from __future__ import annotations

import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .bank import folder_names, resolve_bank
from .context import SourceContext
from .backup import backup_database
from .errors import BseError
from .mapping import UNMATCHED_FOLDER, build_scanner, import_corrections
from .persistence import open_repository
from .pipeline import RunResult, _move_private, _quarantine, run_extract
from .settings import Settings


def _paths(settings: Settings) -> tuple[Path, Path, Path, Path]:
    inbox = Path(settings.files["inbox"]).expanduser().resolve()
    processed = Path(settings.files.get("archive") or inbox.parent / "processed").expanduser().resolve()
    errors = Path(settings.files.get("errors") or settings.files["quarantine"]).expanduser().resolve()
    quarantine = Path(settings.files["quarantine"]).expanduser().resolve()
    duplicate = Path(settings.files.get("duplicate") or inbox.parent / "Duplicate File").expanduser().resolve()
    destinations = (processed, errors, quarantine, duplicate)
    if any(path.is_relative_to(inbox) for path in destinations):
        raise BseError("E-CFG-NOT-ALLOWED", "routing folders must be separate from the inbox")
    for index, left in enumerate(destinations):
        for right in destinations[index + 1:]:
            if left.is_relative_to(right) or right.is_relative_to(left):
                raise BseError("E-CFG-NOT-ALLOWED", "processed, errors and quarantine folders must be separate")
    return inbox, processed, errors, duplicate


def _route(path: Path, result: RunResult, processed: Path, errors: Path, duplicate: Path) -> None:
    if not path.exists():
        return
    try:
        if result.status == "DUPLICATE":
            terminal_name = f"{path.name}.duplicate"
            if (duplicate / terminal_name).exists():
                terminal_name = f"{terminal_name}.{result.run_id}"
            _move_private(path, duplicate, terminal_name)
        elif result.status == "COMPLETED":
            terminal_name = f"{path.name}.processed"
            if (processed / terminal_name).exists():
                terminal_name = f"{terminal_name}.{result.run_id}"
            _move_private(path, processed, terminal_name)
            if result.duplicate_rows:
                report = processed / f"{terminal_name}.duplicate-rows"
                report.write_text(
                    "Duplicate row numbers: " + ", ".join(str(n) for n in result.duplicate_row_numbers) + "\n",
                    encoding="utf-8")
                report.chmod(0o600)
        elif result.status in ("REJECTED", "FAILED"):
            _quarantine(path, errors, result.run_id, result.code or "E-INTERNAL",
                        result.period_from, result.period_to)
        else:
            raise BseError("E-INTERNAL", "watcher received a non-terminal extraction result")
    except OSError:
        raise BseError("E-FILE-ROUTE", "unable to route terminal input file") from None


def apply_corrections(settings: Settings, ctx: SourceContext, path: Path, processed: Path, errors: Path,
                      *, environ=None) -> bool:
    """Apply one corrected unmatched-items workbook and file it away."""
    repo = open_repository(settings.database, environ)
    run_id = str(uuid.uuid4())
    try:
        repo.check_schema()
        counts = import_corrections(repo, path, build_scanner(settings, ctx, environ))
    except BseError as exc:
        print(f"status=REJECTED code={exc.code}")
        _quarantine(path, errors, run_id, exc.code)
        return False
    finally:
        repo.close()
    print(f"status=COMPLETED updated={counts['updated']} skipped={counts['skipped']}")
    name = f"{path.name}.processed"
    _move_private(path, processed, f"{name}.{run_id}" if (processed / name).exists() else name)
    return True


def _recent_runs(settings: Settings, environ) -> int:
    """Statements processed in the last hour, loaded or rejected."""
    since = (datetime.now(timezone.utc) - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S")
    repo = open_repository(settings.database, environ)
    try:
        return repo._execute(f"SELECT COUNT(*) FROM extract_run WHERE started_at>={repo.ph}", (since,))[0][0]
    finally:
        repo.close()


def watch_inbox(settings: Settings, ctx: SourceContext, *, environ=None, poll_seconds: int | None = None,
                bank: str | None = None) -> None:
    """Statements in '<inbox>/<bank name>/' belong to that bank. Files directly in the inbox use 'bank', or
    the only configured one; with several banks they are left where they are."""
    poll = settings.watcher["poll_seconds"] if poll_seconds is None else poll_seconds
    if not isinstance(poll, int) or isinstance(poll, bool) or not 1 <= poll <= 3600:
        raise BseError("E-CFG-NOT-ALLOWED", "watcher poll interval must be from 1 to 3600 seconds")
    banks = folder_names(settings.banks)
    if not banks or bank is not None:
        resolve_bank(banks, bank)  # stop at start-up, before any file is touched
    default = bank if bank is not None else (banks[0] if len(banks) == 1 else None)
    declined: dict[Path, tuple[int, int]] = {}  # left in place until changed or the watcher restarts
    inbox, processed, errors, duplicate = _paths(settings)
    try:
        inbox.mkdir(mode=0o700, parents=True, exist_ok=True)
        corrections = inbox / UNMATCHED_FOLDER
        corrections.mkdir(mode=0o700, exist_ok=True)
        folders = {inbox / name: name for name in banks}
        for folder in folders:
            folder.mkdir(mode=0o700, exist_ok=True)
    except OSError:
        raise BseError("E-FILE-ACCESS", "unable to prepare inbox") from None
    print(f"watcher started poll_seconds={poll} stable_scans=2")
    signatures: dict[Path, tuple[int, int, int]] = {}

    while True:
        present: set[Path] = set()
        try:
            entries = [p for folder in (inbox, corrections, *folders) if not folder.is_symlink()
                       for p in folder.iterdir()]
        except OSError:
            raise BseError("E-FILE-ACCESS", "unable to scan inbox") from None

        for path in entries:
            if path.is_symlink() or not path.is_file() or path.suffix.lower() not in (".xlsx", ".xls"):
                continue
            present.add(path)
            try:
                stat = path.stat()
            except FileNotFoundError:
                present.discard(path)
                continue
            current = (stat.st_size, stat.st_mtime_ns)
            if declined.get(path) == current:
                continue
            previous = signatures.get(path)
            count = previous[2] + 1 if previous and previous[:2] == current else 1
            signatures[path] = (*current, count)
            if count < 2:
                continue

            signatures.pop(path, None)
            if path.parent == corrections:
                backup_database(settings.database, "watch")  # stops the watcher if the copy fails
                apply_corrections(settings, ctx, path, processed, errors, environ=environ)
                continue
            chosen = folders.get(path.parent, default)
            reason = "put the file in its bank's folder" if chosen is None else (
                "hourly limit reached" if _recent_runs(settings, environ) >= settings.security[
                    "max_statements_per_hour"] else None)
            if reason:
                print(f"status=WAITING file={path.name} detail={reason}")
                if chosen is None:
                    declined[path] = current
                continue
            result = run_extract(settings, ctx, str(path), defer_file_routing=True, environ=environ, bank=chosen)
            print(result.summary())
            _route(path, result, processed, errors, duplicate)

        signatures = {path: value for path, value in signatures.items() if path in present}
        time.sleep(poll)
