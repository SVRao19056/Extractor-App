"""Typed errors. Messages carry a code and safe detail only: never cell values, names or hashes."""

from __future__ import annotations

# code prefix -> (CLI exit code, quarantine the input file?)
_CLASSES = (
    ("E-CFG-", 2, False),
    ("E-KEY-", 2, False),
    ("E-PII-", 2, False),
    ("E-FILE-", 3, True),
    ("E-LAYOUT-", 3, True),
    ("E-PARSE-", 3, True),
    ("E-CURRENCY-", 3, True),
    ("E-BANK-", 3, True),
    ("E-RECON", 3, True),
    ("E-PERIOD", 3, True),
    ("E-DB-", 4, False),
    ("E-AUDIT-", 5, False),
)


class BseError(Exception):
    """detail must never contain cell values, identifiers or secrets."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}{': ' + detail if detail else ''}")
        self.code = code
        self.detail = detail

    @property
    def exit_code(self) -> int:
        for prefix, exit_code, _ in _CLASSES:
            if self.code.startswith(prefix):
                return exit_code
        return 1

    @property
    def quarantine(self) -> bool:
        for prefix, _, quarantine in _CLASSES:
            if self.code.startswith(prefix):
                return quarantine
        return False

    @property
    def is_db(self) -> bool:
        return self.code.startswith("E-DB-")
