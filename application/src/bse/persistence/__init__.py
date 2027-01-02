from __future__ import annotations

from ..errors import BseError
from .base import Repository
from .postgres import PostgresRepository
from .sqlite import SqliteRepository


def open_repository(db_cfg: dict, environ=None) -> Repository:
    driver = db_cfg["driver"]
    if driver == "sqlite":
        repo: Repository = SqliteRepository(db_cfg["path"])
    elif driver == "postgres":
        repo = PostgresRepository(db_cfg, environ)
    else:
        raise BseError("E-CFG-MISSING", "database.driver")
    repo.connect()
    return repo
