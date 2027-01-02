"""Structured logging with a field allow-list (SEC-09). Unknown fields are dropped, never printed."""

from __future__ import annotations

import json
import logging
import sys

ALLOWED_FIELDS = frozenset(
    {
        "code",
        "env",
        "profile_id",
        "profile_version",
        "region",
        "currency",
        "rows_read",
        "rows_loaded",
        "warnings",
        "pii_findings",
        "settings_digest",
        "file_sha256",
        "status",
        "run_id",
        "stage",
        "exception_type",
        "seq",
        "applied",
        "count",
        "dropped_fields",
    }
)

_logger = logging.getLogger("bse")


def configure(level: str = "INFO") -> None:
    _logger.handlers.clear()
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(message)s"))
    _logger.addHandler(handler)
    _logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    _logger.propagate = False


def log(level: str, event: str, **fields) -> None:
    kept = {k: v for k, v in fields.items() if k in ALLOWED_FIELDS}
    dropped = len(fields) - len(kept)
    if dropped:
        kept["dropped_fields"] = dropped
    _logger.log(
        getattr(logging, level.upper(), logging.INFO),
        json.dumps({"event": event, **kept}, sort_keys=True, ensure_ascii=True, default=str),
    )
