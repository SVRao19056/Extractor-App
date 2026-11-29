from __future__ import annotations

from ..errors import BseError
from .base import Repository


def open_repository(db_cfg: dict, environ=None) -> Repository:
    driver = db_cfg["driver"]
    if driver == "sqlite":
        from .sqlite import SqliteRepository
        repo: Repository = SqliteRepository(db_cfg["path"])
    elif driver == "postgres":
        from .postgres import PostgresRepository
        repo = PostgresRepository(db_cfg, environ)
    else:
        raise BseError("E-CFG-MISSING", "database.driver")
    repo.connect()
    return repo
