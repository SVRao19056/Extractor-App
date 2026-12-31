"""Copy the database before anything changes its data or schema."""
from __future__ import annotations

import os
import re
import sqlite3
from datetime import datetime
from pathlib import Path

from .errors import BseError


def backup_database(database: dict, reason: str) -> Path | None:
    """Write a checked copy to '<database folder>/backups'. Returns None when there is nothing to copy.

    Raises BseError if the copy cannot be made, so that the caller does not go on to change the data.
    Only the newest database["backup_retain"] backups of this database are kept (default 10).
    """
    if database.get("driver", "sqlite") != "sqlite":
        print("warning: automatic backup covers SQLite only; back up this database yourself")
        return None
    source = Path(database["path"]).expanduser()
    if not source.is_file():
        return None
    folder = source.parent / "backups"
    stamp = f"{datetime.now():%Y%m%d-%H%M%S-%f}"
    target = folder / f"{source.stem}-{stamp}-{reason}{source.suffix}"
    try:
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        for attempt in range(100):
            candidate = target if attempt == 0 else folder / f"{source.stem}-{stamp}-{reason}-{attempt}{source.suffix}"
            try:
                os.close(os.open(candidate, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
                target = candidate
                break
            except FileExistsError:
                if attempt == 99:
                    raise
        original, copy = sqlite3.connect(source), sqlite3.connect(target)
        try:
            original.backup(copy)  # consistent even while another process is writing
            healthy = copy.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        finally:
            copy.close()
            original.close()
    except (OSError, sqlite3.Error):
        healthy = False
    if not healthy:
        target.unlink(missing_ok=True)
        raise BseError("E-FILE-ACCESS", "database backup failed; nothing was changed")
    _prune(folder, source, target, database.get("backup_retain", 10))
    return target


def _prune(folder: Path, source: Path, newest: Path, retain: int) -> None:
    """Delete this database's oldest backups. Only files named by backup_database are ever touched."""
    ours = re.compile(rf"{re.escape(source.stem)}-\d{{8}}-\d{{6}}-\d{{6}}-[a-z0-9-]+{re.escape(source.suffix)}")
    older = sorted((p for p in folder.iterdir() if p != newest and ours.fullmatch(p.name)),
                   key=lambda p: p.name, reverse=True)  # names start with the timestamp
    for path in older[retain - 1:]:
        try:
            path.unlink()
        except OSError:  # the new backup is safe, so the change may go ahead
            print(f"warning: could not delete old backup {path.name}")
