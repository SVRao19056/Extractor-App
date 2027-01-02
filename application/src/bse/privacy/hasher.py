"""M5: HMAC-SHA-256 pseudonymisation with a secret key and domain separation (ADR-02, SEC-01..03)."""

from __future__ import annotations

import hashlib
import hmac
import re
import unicodedata

_SEP = b"\x1f"
MIN_KEY_BYTES = 32  # Minimum key length required by the keyed-hash policy.


def normalise(domain: str, value: str) -> str:
    v = unicodedata.normalize("NFKC", str(value)).strip()
    if domain == "account_number":
        return re.sub(r"[\s\-]", "", v).upper()
    return re.sub(r"\s+", " ", v).casefold()


class PiiHasher:
    def __init__(self, key: bytes, key_id: str, token_hex_len: int = 12):
        if len(key) < MIN_KEY_BYTES:
            raise ValueError("key too short")
        self._key = key
        self.key_id = key_id
        self._n = token_hex_len

    def __repr__(self) -> str:
        return f"PiiHasher(key_id={self.key_id!r})"

    def hash_field(self, domain: str, value: str) -> str:
        msg = domain.encode("utf-8") + _SEP + normalise(domain, value).encode("utf-8")
        return hmac.new(self._key, msg, hashlib.sha256).hexdigest()

    @property
    def token_hex_len(self) -> int:
        return self._n

    def token(self, category: str, value: str) -> str:
        digest = self.hash_field(f"pii_token:{category}", value)
        return f"[PII:{category}:{digest[: self._n]}]"

    def fingerprint(self, parts) -> str:
        msg = b"row_fingerprint" + _SEP + _SEP.join(str(p).encode("utf-8") for p in parts)
        return hmac.new(self._key, msg, hashlib.sha256).hexdigest()

    @staticmethod
    def equal(a: str, b: str) -> bool:
        return hmac.compare_digest(a, b)
