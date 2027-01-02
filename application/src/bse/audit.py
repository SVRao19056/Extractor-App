"""M8: tamper-evident runtime audit chain (ADR-08, FR-15). Details are allow-listed (SEC-09)."""

from __future__ import annotations

import getpass
import hashlib
import hmac
import json

from .errors import BseError
from .persistence.base import Repository, utc_now

ALLOWED_DETAIL = frozenset(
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
        "applied",
    }
)
EVENT_TYPES = frozenset(
    {
        "RUN_STARTED",
        "RUN_COMPLETED",
        "RUN_REJECTED",
        "RUN_FAILED",
        "RUN_DUPLICATE",
        "RUN_DRY",
        "SETTINGS_CHANGED",
        "MIGRATION_APPLIED",
    }
)
GENESIS = "0" * 64


def _canonical(event_ts, run_id, actor, event_type, detail: dict) -> str:
    return json.dumps(
        {
            "event_ts": event_ts,
            "run_id": run_id,
            "actor": actor,
            "event_type": event_type,
            "detail": detail,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )


def _hash(key: bytes, prev_hash: str, canonical: str) -> str:
    return hmac.new(
        key, (prev_hash + "\x1f" + canonical).encode("utf-8"), hashlib.sha256
    ).hexdigest()


def current_actor() -> str:
    try:
        return getpass.getuser()
    except Exception:  # noqa: BLE001
        return "unknown"


class AuditLogger:
    def __init__(self, repo: Repository, audit_key: bytes, actor: str | None = None):
        self._repo, self._key, self._actor = repo, audit_key, actor or current_actor()

    def event(self, event_type: str, run_id: str | None, detail: dict | None = None) -> int:
        if event_type not in EVENT_TYPES:
            raise ValueError("unknown audit event type")
        clean = {k: v for k, v in (detail or {}).items() if k in ALLOWED_DETAIL and v is not None}
        ts = utc_now()
        repo = self._repo
        repo.begin()
        try:
            seq, prev = repo.audit_tail()
            canonical = _canonical(ts, run_id, self._actor, event_type, clean)
            repo.audit_insert(
                {
                    "event_ts": ts,
                    "run_id": run_id,
                    "actor": self._actor,
                    "event_type": event_type,
                    "detail_json": json.dumps(
                        clean, sort_keys=True, separators=(",", ":"), ensure_ascii=True
                    ),
                    "prev_hash": prev,
                    "event_hash": _hash(self._key, prev, canonical),
                }
            )
            repo.commit()
        except BseError:
            repo.rollback()
            raise
        return seq + 1

    def verify_chain(self) -> tuple[int, int]:
        """Return (first_broken_seq or 0, number_of_events)."""
        prev, count = GENESIS, 0
        for (
            seq,
            ts,
            run_id,
            actor,
            etype,
            detail_json,
            prev_hash,
            event_hash,
        ) in self._repo.audit_rows():
            count += 1
            try:
                detail = json.loads(detail_json)
            except ValueError:
                return seq, count
            expected = _hash(self._key, prev, _canonical(ts, run_id, actor, etype, detail))
            if prev_hash != prev or not hmac.compare_digest(event_hash, expected):
                return seq, count
            prev = event_hash
        return 0, count
