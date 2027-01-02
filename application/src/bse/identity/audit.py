"""
File: audit.py
Module: bse.identity.audit
Purpose: Implements an append-only, HMAC-SHA256 hash-chained security audit logger
         with cryptographic tamper verification for identity and MFA lifecycle events.
Inputs: 32-byte HMAC audit key, event_type strings, opaque subject IDs, and non-PII detail dicts.
Outputs: Hash-chained audit event records and boolean chain integrity verification results.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import datetime, timezone

HASH_HEX_WIDTH = 64
# Purpose: Defines the fixed hexadecimal width of a SHA-256 digest.

GENESIS_CHAIN_HASH = "0" * HASH_HEX_WIDTH
# Purpose: Represents the previous hash before the first audit event in the SHA-256 chain.

MICROSECOND_PRECISION = 0
# Purpose: Removes subsecond precision from audit timestamps for deterministic records.


class IdentityAuditLogger:
    """
    Purpose: Maintains a tamper-evident, hash-chained list of non-PII identity audit records.
    Inputs: key (bytes) used to compute HMAC-SHA256 links across sequential events.
    Outputs: IdentityAuditLogger instance exposing .event() and .verify().
    """

    def __init__(self, key: bytes) -> None:
        self.key = key
        self.events: list[dict] = []
        self.previous = GENESIS_CHAIN_HASH

    def event(
        self, event_type: str, subject: str | None = None, detail: dict | None = None
    ) -> dict:
        """
        Purpose: Append a canonicalized, HMAC-linked audit event to the in-memory chain.
        Inputs: event_type (str), optional opaque subject (str | None), optional non-PII detail (dict | None).
        Outputs: Recorded event dictionary containing event_ts, subject, event_type, detail, previous, and event_hash.
        """
        record = {
            "event_ts": datetime.now(timezone.utc)
            .replace(microsecond=MICROSECOND_PRECISION)
            .isoformat(),
            "subject": subject,
            "event_type": event_type,
            "detail": detail or {},
            "previous": self.previous,
        }
        canonical = json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        record["event_hash"] = hmac.new(
            self.key, (self.previous + canonical).encode(), hashlib.sha256
        ).hexdigest()
        self.previous = record["event_hash"]
        self.events.append(record)
        return record

    def verify(self) -> bool:
        """
        Purpose: Recompute and verify every HMAC-SHA256 link in the audit chain in constant time.
        Inputs: None.
        Outputs: True if all records are intact and uncorrupted; False if any record or link was altered.
        """
        previous = GENESIS_CHAIN_HASH
        for record in self.events:
            expected_record = {k: v for k, v in record.items() if k != "event_hash"}
            canonical = json.dumps(
                expected_record, sort_keys=True, separators=(",", ":"), ensure_ascii=True
            )
            expected = hmac.new(
                self.key, (previous + canonical).encode(), hashlib.sha256
            ).hexdigest()
            if not hmac.compare_digest(record["event_hash"], expected):
                return False
            previous = record["event_hash"]
        return True
