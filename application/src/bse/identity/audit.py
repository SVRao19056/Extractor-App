from __future__ import annotations

import hashlib
import hmac
import json
from datetime import datetime, timezone


class IdentityAuditLogger:
    def __init__(self, key: bytes) -> None:
        self.key = key
        self.events: list[dict] = []
        self.previous = "0" * 64

    def event(self, event_type: str, subject: str | None = None, detail: dict | None = None) -> dict:
        record = {
            "event_ts": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "subject": subject,
            "event_type": event_type,
            "detail": detail or {},
            "previous": self.previous,
        }
        canonical = json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        record["event_hash"] = hmac.new(self.key, (self.previous + canonical).encode(), hashlib.sha256).hexdigest()
        self.previous = record["event_hash"]
        self.events.append(record)
        return record

    def verify(self) -> bool:
        previous = "0" * 64
        for record in self.events:
            expected_record = {k: v for k, v in record.items() if k != "event_hash"}
            canonical = json.dumps(expected_record, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
            expected = hmac.new(self.key, (previous + canonical).encode(), hashlib.sha256).hexdigest()
            if not hmac.compare_digest(record["event_hash"], expected):
                return False
            previous = record["event_hash"]
        return True
