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


def ask_bank(configured: tuple, filename: str, ask=input, attempts: int = 3) -> str | None:
    """Ask who the statement is from until the answer matches a configured bank.

    Returns None when there is nobody to ask (input closed). Configured names are not listed, and what
    was typed is not logged.
    """
    if not configured:
        raise BseError("E-CFG-BANK", "no banks configured: add [banks] names to user settings")
    hint = " (press Enter for the default)" if len(configured) == 1 else ""
    for _ in range(attempts):
        try:
            given = ask(f"Bank name for {filename}{hint}: ").strip()
        except EOFError:
            return None
        try:
            return resolve_bank(configured, given or None)
        except BseError:
            print("that does not match a bank in your user settings")
    raise BseError("E-CFG-BANK", "bank name does not match any configured bank")


def source_hash(hasher: PiiHasher, name: str) -> str:
    return hasher.hash_field(DOMAIN, name)


def unsourced(repo) -> int:
    """Transactions with no source: loaded before the source was recorded."""
    return repo._execute("SELECT COUNT(*) FROM statement_transaction WHERE source IS NULL")[0][0]


def fill_source(repo, value: str) -> None:
    """Set the source on rows that have none; a row that has one is never changed."""
    repo._execute(f"UPDATE statement_transaction SET source={repo.ph} WHERE source IS NULL", (value,))
