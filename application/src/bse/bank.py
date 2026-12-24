"""Transaction source: a keyed one-way hash (HMAC-SHA256) of a bank name from the user settings."""
from __future__ import annotations

from .errors import BseError
from .privacy.hasher import PiiHasher, normalise

DOMAIN = "bank_name"


def resolve_bank(configured: tuple, given: str | None = None) -> str:
    """The configured spelling of the bank. With one configured bank, the name may be left out."""
    if not configured:
        raise BseError("E-CFG-BANK", "no banks configured: add [banks] names to user settings")
    if given is None:
        if len(configured) == 1:
            return configured[0]
        raise BseError("E-CFG-BANK", "several banks configured: give --bank")
    for name in configured:
        if normalise(DOMAIN, name) == normalise(DOMAIN, given):
            return name
    raise BseError("E-CFG-BANK", "bank name does not match any configured bank")


def source_hash(hasher: PiiHasher, name: str) -> str:
    return hasher.hash_field(DOMAIN, name)
