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


RESERVED_FOLDERS = (
    "unmatched items",
    "unmatched_items",
    "budget_updates",
    "processed",
    "errors",
    "quarantine",
)
ASCII_CONTROL_MAX = 31  # The maximum ordinal for a character that is a control code.


def folder_names(configured: tuple) -> tuple:
    """Each bank's inbox folder is its configured name, which must therefore be a safe folder name."""
    for name in configured:
        if (
            name != name.strip(" .")
            or any(c in '<>:"/\\|?*' or ord(c) <= ASCII_CONTROL_MAX for c in name)
            or name.casefold() in RESERVED_FOLDERS
        ):
            raise BseError("E-CFG-BANK", "a bank name cannot be used as a folder name")
    return configured


def verify_account(repo, source: str, account_hash: str, holder_hash: str, **options) -> None:
    """Reject a statement whose account is not this bank's.

    An account is known for a bank when it was registered, or statements for it are already loaded under
    that bank. This proves which account a file names; it cannot prove that the bank produced the file.
    """
    single_bank = options["single_bank"]
    required = options["required"]
    ph = repo.ph
    known = repo._execute(
        f"SELECT source,holder_hash FROM bank_account WHERE account_hash={ph}", (account_hash,)
    )
    known += repo._execute(
        "SELECT DISTINCT t.source,s.holder_hash FROM statement s JOIN statement_transaction t "
        f"ON t.statement_id=s.statement_id WHERE s.account_hash={ph}",
        (account_hash,),
    )
    # History loaded before sources were recorded belongs to the only bank there is.
    holders = {
        holder for owner, holder in known if owner == source or (owner is None and single_bank)
    }
    if holders:
        if holder_hash not in holders:
            raise BseError(
                "E-BANK-MISMATCH", "the account holder differs from the one known for this account"
            )
        return
    if known:
        raise BseError("E-BANK-MISMATCH", "this account belongs to a different bank")
    if required:
        raise BseError(
            "E-BANK-UNKNOWN", "account not registered for this bank: run 'bse bank enrol'"
        )


def enrol(repo, source: str, account_hash: str, holder_hash: str, when: str) -> None:
    repo._execute(
        repo._ignore_insert(
            "bank_account", ("source", "account_hash", "holder_hash", "enrolled_at")
        ),
        (source, account_hash, holder_hash, when),
    )


def source_hash(hasher: PiiHasher, name: str) -> str:
    return hasher.hash_field(DOMAIN, name)


def unsourced(repo) -> int:
    """Transactions with no source: loaded before the source was recorded."""
    return repo._execute("SELECT COUNT(*) FROM statement_transaction WHERE source IS NULL")[0][0]


def fill_source(repo, value: str) -> None:
    """Set the source on rows that have none; a row that has one is never changed."""
    repo._execute(
        f"UPDATE statement_transaction SET source={repo.ph} WHERE source IS NULL", (value,)
    )
