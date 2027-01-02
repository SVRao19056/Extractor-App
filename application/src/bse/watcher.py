"""Foreground inbox polling with stability checks and terminal file routing."""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .bank import folder_names, resolve_bank
from .context import SourceContext
from .errors import BseError
from .intake import KINDS, UNMATCHED, handle, prepare
from .persistence import open_repository
from .pipeline import RunResult, _move_private, _quarantine, run_extract
from .settings import Settings

MAX_POLL_SECONDS = 3600  # Maximum watcher polling interval accepted at startup.
STABLE_SCAN_COUNT = 2  # Number of unchanged scans required before a file is processed.


def _prepare_watch_folders(settings):
    inbox, _, _, _ = _paths(settings)
    try:
        inbox.mkdir(mode=0o700, parents=True, exist_ok=True)
        prepare(inbox)
        updates = {inbox / kind: kind for kind in KINDS}
        if (inbox / "Unmatched Items").is_dir():
            updates[inbox / "Unmatched Items"] = UNMATCHED
        folders = {inbox / name: name for name in folder_names(settings.banks)}
        for folder in folders:
            folder.mkdir(mode=0o700, exist_ok=True)
    except OSError:
        raise BseError("E-FILE-ACCESS", "unable to prepare inbox") from None
    return inbox, updates, folders


def _scan_watch_entries(inbox, updates, folders):
    try:
        for folder, name in list(folders.items()):
            if folder.parent == inbox and folder.is_dir():
                folders.update(
                    {sub: name for sub in folder.iterdir() if sub.is_dir() and not sub.is_symlink()}
                )
        return [
            p
            for folder in (inbox, *updates, *folders)
            if not folder.is_symlink()
            for p in folder.iterdir()
        ]
    except OSError:
        raise BseError("E-FILE-ACCESS", "unable to scan inbox") from None


def _prune_signatures(signatures, present):
    return {path: value for path, value in signatures.items() if path in present}


def _validated_poll(settings, poll_seconds):
    poll = settings.watcher["poll_seconds"] if poll_seconds is None else poll_seconds
    if not isinstance(poll, int) or isinstance(poll, bool) or not 1 <= poll <= MAX_POLL_SECONDS:
        raise BseError("E-CFG-NOT-ALLOWED", "watcher poll interval must be from 1 to 3600 seconds")
    return poll


def _resolve_watch_banks(settings, bank):
    banks = folder_names(settings.banks)
    if not banks or bank is not None:
        resolve_bank(banks, bank)
    default = bank if bank is not None else (banks[0] if len(banks) == 1 else None)
    return banks, default


def _paths(settings: Settings) -> tuple[Path, Path, Path, Path]:
    inbox = Path(settings.files["inbox"]).expanduser().resolve()
    processed = (
        Path(settings.files.get("archive") or inbox.parent / "processed").expanduser().resolve()
    )
    errors = (
        Path(settings.files.get("errors") or settings.files["quarantine"]).expanduser().resolve()
    )
    quarantine = Path(settings.files["quarantine"]).expanduser().resolve()
    duplicate = (
        Path(settings.files.get("duplicate") or inbox.parent / "Duplicate File")
        .expanduser()
        .resolve()
    )
    destinations = (processed, errors, quarantine, duplicate)
    if any(path.is_relative_to(inbox) for path in destinations):
        raise BseError("E-CFG-NOT-ALLOWED", "routing folders must be separate from the inbox")
    for index, left in enumerate(destinations):
        for right in destinations[index + 1 :]:
            if left.is_relative_to(right) or right.is_relative_to(left):
                raise BseError(
                    "E-CFG-NOT-ALLOWED", "processed, errors and quarantine folders must be separate"
                )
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
                    "Duplicate row numbers: "
                    + ", ".join(str(n) for n in result.duplicate_row_numbers)
                    + "\n",
                    encoding="utf-8",
                )
                report.chmod(0o600)
        elif result.status in ("REJECTED", "FAILED"):
            _quarantine(
                path,
                errors,
                result.run_id,
                result.code or "E-INTERNAL",
                result.period_from,
                result.period_to,
            )
        else:
            raise BseError("E-INTERNAL", "watcher received a non-terminal extraction result")
    except OSError:
        raise BseError("E-FILE-ROUTE", "unable to route terminal input file") from None


def _recent_runs(settings: Settings, environ) -> int:
    """Statements processed in the last hour, loaded or rejected."""
    since = (datetime.now(timezone.utc) - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S")
    repo = open_repository(settings.database, environ)
    try:
        return repo._execute(
            f"SELECT COUNT(*) FROM extract_run WHERE started_at>={repo.ph}", (since,)
        )[0][0]
    finally:
        repo.close()


def watch_inbox(
    settings: Settings,
    ctx: SourceContext,
    *,
    environ=None,
    poll_seconds: int | None = None,
    bank: str | None = None,
) -> None:
    """Statements in '<inbox>/<bank name>/' belong to that bank. Files directly in the inbox use 'bank', or
    the only configured one; with several banks they are left where they are."""
    poll = _validated_poll(settings, poll_seconds)
    banks, default = _resolve_watch_banks(settings, bank)
    declined: dict[
        Path, tuple[int, int]
    ] = {}  # left in place until changed or the watcher restarts
    inbox, processed, errors, duplicate = _paths(settings)
    inbox, updates, folders = _prepare_watch_folders(settings)
    print(f"watcher started poll_seconds={poll} stable_scans={STABLE_SCAN_COUNT}")
    signatures: dict[Path, tuple[int, int, int]] = {}

    while True:
        present: set[Path] = set()
        entries = _scan_watch_entries(inbox, updates, folders)

        for path in entries:
            if (
                path.is_symlink()
                or not path.is_file()
                or path.suffix.lower() not in (".xlsx", ".xls")
            ):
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
            if count < STABLE_SCAN_COUNT:
                continue

            signatures.pop(path, None)
            if path.parent in updates:
                kind = updates[path.parent]
                handle(settings, path, kind, inbox / kind, environ=environ)
                continue
            chosen = folders.get(path.parent, default)
            reason = (
                "put the file in its bank's folder"
                if chosen is None
                else (
                    "hourly limit reached"
                    if _recent_runs(settings, environ)
                    >= settings.security["max_statements_per_hour"]
                    else None
                )
            )
            if reason:
                print(f"status=WAITING file={path.name} detail={reason}")
                if chosen is None:
                    declined[path] = current
                continue
            try:
                result = run_extract(
                    settings, ctx, str(path), defer_file_routing=True, environ=environ, bank=chosen
                )
            except BseError as exc:  # for example settings that contradict the registration
                print(f"status=REJECTED code={exc.code} file={path.name}")
                declined[path] = current
                continue
            print(result.summary())
            _route(path, result, processed, errors, duplicate)

        signatures = _prune_signatures(signatures, present)
        time.sleep(poll)
