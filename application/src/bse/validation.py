"""M6: validations that need the whole statement (FR-10, FR-12)."""

from __future__ import annotations

from .errors import BseError


def check_currency(file_code, configured: str) -> None:
    code = str(file_code).strip().upper() if file_code is not None else ""
    if code != configured:
        raise BseError(
            "E-CURRENCY-MISMATCH", "currency in the file differs from the configured currency"
        )


def reconcile(rows, order: str) -> int:
    """Count rows where the running balance does not follow from the previous row."""
    bad = 0
    for i in range(1, len(rows)):
        if order == "asc":
            ok = (
                rows[i].ledger_balance_minor
                == rows[i - 1].ledger_balance_minor + rows[i].amount_minor
            )
        else:  # newest first: older row balance plus the newer row's amount equals the newer balance
            ok = (
                rows[i].ledger_balance_minor + rows[i - 1].amount_minor
                == rows[i - 1].ledger_balance_minor
            )
        bad += 0 if ok else 1
    return bad


def outside_period(rows, period_from, period_to) -> int:
    return sum(1 for r in rows if not (period_from <= r.movement_date <= period_to))
