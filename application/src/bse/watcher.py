"""Foreground inbox polling with stability checks and terminal file routing."""
from __future__ import annotations

import time
from pathlib import Path

from .context import SourceContext
from .errors import BseError
from .pipeline import RunResult, _move_private, _quarantine, run_extract
from .settings import Settings


def _paths(settings: Settings) -> tuple[Path, Path, Path]:
    inbox = Path(settings.files["inbox"]).expanduser().resolve()
    processed = Path(settings.files.get("archive") or inbox.parent / "processed").expanduser().resolve()
    errors = Path(settings.files.get("errors") or settings.files["quarantine"]).expanduser().resolve()
    quarantine = Path(settings.files["quarantine"]).expanduser().resolve()
    destinations = (processed, errors, quarantine)
    if any(path.is_relative_to(inbox) for path in destinations):
        raise BseError("E-CFG-NOT-ALLOWED", "routing folders must be separate from the inbox")
    for index, left in enumerate(destinations):
        for right in destinations[index + 1:]:
            if left.is_relative_to(right) or right.is_relative_to(left):
                raise BseError("E-CFG-NOT-ALLOWED", "processed, errors and quarantine folders must be separate")
    return inbox, processed, errors


def _route(path: Path, result: RunResult, processed: Path, errors: Path) -> None:
    if not path.exists():
        return
    try:
        if result.status in ("COMPLETED", "DUPLICATE"):
            terminal_name = f"{path.name}.processed"
            if (processed / terminal_name).exists():
                terminal_name = f"{terminal_name}.{result.run_id}"
            _move_private(path, processed, terminal_name)
        elif result.status in ("REJECTED", "FAILED"):
            _quarantine(path, errors, result.run_id, result.code or "E-INTERNAL")
        else:
            raise BseError("E-INTERNAL", "watcher received a non-terminal extraction result")
    except OSError:
        raise BseError("E-FILE-ROUTE", "unable to route terminal input file") from None


def watch_inbox(settings: Settings, ctx: SourceContext, *, environ=None, poll_seconds: int | None = None) -> None:
    poll = settings.watcher["poll_seconds"] if poll_seconds is None else poll_seconds
    if not isinstance(poll, int) or isinstance(poll, bool) or not 1 <= poll <= 3600:
        raise BseError("E-CFG-NOT-ALLOWED", "watcher poll interval must be from 1 to 3600 seconds")
    inbox, processed, errors = _paths(settings)
    try:
        inbox.mkdir(mode=0o700, parents=True, exist_ok=True)
    except OSError:
        raise BseError("E-FILE-ACCESS", "unable to prepare inbox") from None
    print(f"watcher started poll_seconds={poll} stable_scans=2")
    signatures: dict[Path, tuple[int, int, int]] = {}

    while True:
        present: set[Path] = set()
        try:
            entries = tuple(inbox.iterdir())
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
            previous = signatures.get(path)
            count = previous[2] + 1 if previous and previous[:2] == current else 1
            signatures[path] = (*current, count)
            if count < 2:
                continue

            signatures.pop(path, None)
            result = run_extract(settings, ctx, str(path), defer_file_routing=True, environ=environ)
            print(result.summary())
            _route(path, result, processed, errors)

        signatures = {path: value for path, value in signatures.items() if path in present}
        time.sleep(poll)
