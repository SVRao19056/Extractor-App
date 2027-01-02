"""M4: transaction table: verify headings, then type every data row (FR-03, FR-04)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from ..context import SourceContext
from ..errors import BseError
from .dates import parse_date
from .header_block import norm_heading
from .money import parse_money


@dataclass
class RawTxn:
    row_no: int
    movement_date: date
    value_date: date
    description: str
    amount_minor: int
    ledger_balance_minor: int


def _empty(row) -> bool:
    return all(c is None or (isinstance(c, str) and not c.strip()) for c in row)


def verify_headings(rows: list, ctx: SourceContext) -> None:
    prof = ctx.profile
    expected = [norm_heading(h) for h in prof.columns.values()]
    if prof.header_row > len(rows):
        raise BseError(
            "E-LAYOUT-HEADER-MISMATCH", "table header row is beyond the end of the sheet"
        )
    header = rows[prof.header_row - 1]
    found = [norm_heading(c) if c is not None else "" for c in header[: len(expected)]]
    extra = [c for c in header[len(expected) :] if c not in (None, "")]
    if found != expected or extra:
        raise BseError(
            "E-LAYOUT-HEADER-MISMATCH",
            f"headings in row {prof.header_row} do not match the profile",
        )


def _amount(cells: dict, exponent: int, locale, row: int) -> int:
    """One signed amount column, or separate debit (money out) and credit (money in) columns."""
    if "amount" in cells:
        return parse_money(cells["amount"], exponent, locale, field="amount", row=row)
    debit, credit = (
        abs(parse_money(cells[f], exponent, locale, optional=True, field=f, row=row) or 0)
        for f in ("debit", "credit")
    )
    if (debit and credit) or all(cells[f] in (None, "") for f in ("debit", "credit")):
        raise BseError("E-PARSE-MONEY", f"row {row} needs exactly one of debit and credit")
    return credit - debit


def parse_table(
    rows: list, ctx: SourceContext, max_description_chars: int
) -> tuple[list[RawTxn], int]:
    prof, loc, exp = ctx.profile, ctx.locale, ctx.currency.exponent
    fields = list(prof.columns)
    verify_headings(rows, ctx)
    out: list[RawTxn] = []
    seen_empty = False
    numeric_cells = 0
    for offset, row in enumerate(rows[prof.header_row :], start=prof.header_row + 1):
        if _empty(row):
            seen_empty = True
            continue
        if seen_empty:
            raise BseError("E-LAYOUT-GAP", f"data found after an empty row (row {offset})")
        cells = dict(zip(fields, list(row) + [None] * len(fields), strict=False))
        for f in ("amount", "debit", "credit", "ledger_balance"):
            if isinstance(cells.get(f), float):
                numeric_cells += 1
        desc = cells["description"]
        desc = "" if desc is None else (desc if isinstance(desc, str) else str(desc))
        desc = desc.strip()
        if len(desc) > max_description_chars:
            raise BseError("E-PARSE-TOO-LONG", f"description row {offset} exceeds the limit")
        out.append(
            RawTxn(
                row_no=offset,
                movement_date=parse_date(
                    cells["movement_date"], loc, field="movement_date", row=offset
                ),
                value_date=parse_date(cells["value_date"], loc, field="value_date", row=offset),
                description=desc,
                amount_minor=_amount(cells, exp, loc, offset),
                ledger_balance_minor=parse_money(
                    cells["ledger_balance"], exp, loc, field="ledger_balance", row=offset
                ),
            )
        )
    if not out:
        raise BseError("E-LAYOUT-NO-DATA", "no data rows after the header")
    return out, numeric_cells
