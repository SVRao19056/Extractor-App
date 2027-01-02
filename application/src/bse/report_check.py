"""Reconcile a generated report's totals with the transaction rows in the same workbook.

Deliberately independent of the code that builds the report: it reads only the spreadsheet, so an
error in the application's calculations cannot repeat itself here.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date

import openpyxl

from .errors import BseError

UNPLACED = "Spend not in a Major Category"
REPORT_TOLERANCE = 0.011  # Maximum allowed report reconciliation difference in currency units.


def _key(value) -> str:
    return " ".join(str(value or "").split()).casefold()


def _num(value) -> float:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0.0


class _Checks:
    def __init__(self):
        self.results: list[tuple[str, bool | None, str]] = []

    def equal(self, name: str, pairs) -> None:
        """pairs: (label, value expected from the transactions, value shown)."""
        pairs = list(pairs)
        wrong = [
            f"{label}: expected {want:.2f}, shown {got:.2f}"
            for label, want, got in pairs
            if abs(want - got) > REPORT_TOLERANCE
        ]
        self.results.append(
            (name, not wrong, "; ".join(wrong[:10]) if wrong else f"{len(pairs)} values")
        )

    def skip(self, name: str, reason: str) -> None:
        self.results.append((name, None, reason))


def _rollup(wb, majors: list[str]):
    """Category -> major, following the parents listed on the Categories tab."""
    parents = {}
    if "Categories" in wb.sheetnames:
        for row in wb["Categories"].iter_rows(min_row=2, min_col=2, max_col=3, values_only=True):
            if row[0] and row[1]:
                parents[_key(row[0])] = _key(row[1])
    names = {_key(m): m for m in majors}

    def major_of(category):
        key, seen = _key(category), set()
        while key not in names and key in parents and key not in seen:
            seen.add(key)
            key = parents[key]
        return names.get(key)

    return major_of


def _collect_period_metrics(ws, totals_row, major_of, majors):
    spent, unplaced, columns = defaultdict(float), defaultdict(float), defaultdict(float)
    positive_rows, column_cells, total, credits, dates = [], [], 0.0, 0.0, []
    bank = defaultdict(float)
    for row in range(9, totals_row):
        amount = ws.cell(row, 6).value
        if not isinstance(amount, (int, float)):
            continue
        positive = max(-amount, 0)
        label = f"row {row}"
        positive_rows.append((label, positive, _num(ws.cell(row, 9).value)))
        total += positive
        credits += max(amount, 0)
        when = ws.cell(row, 1).value
        if isinstance(when, date):
            dates.append(when)
        major = major_of(ws.cell(row, 5).value)
        if major:
            spent[major] += positive
            if isinstance(when, date):
                bank[major] += positive
        elif positive:
            unplaced[
                _key(ws.cell(row, 5).value)
                if ws.cell(row, 5).value not in (None, "-")
                else "no category"
            ] += positive
        for index, name in enumerate(majors):
            shown = _num(ws.cell(row, 11 + index).value)
            columns[name] += shown
            column_cells.append((f"{label} {name}", positive if major == name else 0.0, shown))
    return spent, unplaced, columns, positive_rows, column_cells, total, credits, dates, bank


def _period_tab(wb, checks: _Checks):
    ws = next((s for s in wb.worksheets if _key(s["A8"].value) == "data mov."), None)
    if ws is None:
        raise BseError("E-FILE-FORMAT", "no transaction tab found in this workbook")
    majors = []
    for column in range(11, ws.max_column + 1):
        if not ws.cell(8, column).value:
            break
        majors.append(ws.cell(8, column).value)
    totals_row = next(
        (r for r in range(9, ws.max_row + 1) if ws.cell(r, 1).value == "Totals"), None
    )
    if not majors or totals_row is None:
        raise BseError("E-FILE-FORMAT", "the transaction tab has no category columns or Totals row")

    major_of = _rollup(wb, majors)
    spent, unplaced, columns, positive_rows, column_cells, total, credits, dates, bank = (
        _collect_period_metrics(ws, totals_row, major_of, majors)
    )

    checks.equal("Each transaction's positive amount", positive_rows)
    checks.equal("Each transaction is in its category's column", column_cells)
    checks.equal(
        "Totals row",
        [("all spend", total, _num(ws.cell(totals_row, 9).value))]
        + [
            (name, columns[name], _num(ws.cell(totals_row, 11 + i).value))
            for i, name in enumerate(majors)
        ],
    )
    checks.equal(
        "Expenses in the period (row 4)",
        [(name, spent[name], _num(ws.cell(4, 7 + i).value)) for i, name in enumerate(majors)],
    )

    listed = {}
    start = next(
        (r for r in range(totals_row, ws.max_row + 1) if ws.cell(r, 3).value == UNPLACED), None
    )
    if start:
        for row in range(start + 1, ws.max_row + 1):
            if not ws.cell(row, 3).value:
                break
            name = _key(ws.cell(row, 3).value)
            listed["no category" if name == "no category" else name] = _num(ws.cell(row, 6).value)
    checks.equal(
        UNPLACED, [(n, unplaced.get(n, 0.0), listed.get(n, 0.0)) for n in {*unplaced, *listed}]
    )
    checks.equal(
        "Columns plus unplaced spend equal total spend",
        [("total", total, sum(spent.values()) + sum(listed.values()))],
    )

    shared = next(
        (
            (r, _num(ws.cell(r, 8).value))
            for r in range(totals_row, ws.max_row + 1)
            if _key(ws.cell(r, 7).value) == "total shared expense"
        ),
        None,
    )
    if shared:
        checks.equal(
            "Each share is half the shared total",
            [("each share", shared[1] / 2, _num(ws.cell(shared[0] + 1, 8).value))],
        )
    return majors, bank, credits, dates


def _income_tab(wb, checks: _Checks, credits: float, dates: list) -> None:
    if "Income Deposited" not in wb.sheetnames:
        checks.skip("Income Deposited", "tab not present")
        return
    rows = list(wb["Income Deposited"].iter_rows(min_row=2, max_col=4, values_only=True))
    detail = [r for r in rows if r[0] != "Total" and r[0]]
    shown = next((_num(r[3]) for r in rows if r[0] == "Total"), 0.0)
    checks.equal("Income Deposited total", [("total", sum(_num(r[3]) for r in detail), shown)])
    if dates:
        first, last = min(dates).strftime("%Y-%m-%d"), max(dates).strftime("%Y-%m-%d")
        checks.equal(
            "Deposits match incoming transactions in the period",
            [
                (
                    "deposits",
                    credits,
                    sum(_num(r[3]) for r in detail if first <= str(r[0])[:10] <= last),
                )
            ],
        )


def _rolling_tab(wb, checks: _Checks, majors: list, spent: dict, complete: bool) -> None:
    ws = wb["Rolling Income Expenditure"]
    total_row = next(
        (r for r in range(5, ws.max_row + 1) if ws.cell(r, 1).value == "Total till date"), None
    )
    if total_row is None:
        raise BseError("E-FILE-FORMAT", "the rolling tab has no 'Total till date' row")
    column = {ws.cell(3, c).value: c for c in range(2, ws.max_column + 1, 2) if ws.cell(3, c).value}
    months = range(5, total_row)
    checks.equal(
        "Total till date equals the month rows",
        [
            (n, sum(_num(ws.cell(r, c).value) for r in months), _num(ws.cell(total_row, c).value))
            for n, c in column.items()
        ],
    )
    if months:
        checks.equal(
            "Year-to-date remaining on the total row",
            [
                (
                    n,
                    _num(ws.cell(total_row - 1, c + 1).value),
                    _num(ws.cell(total_row, c + 1).value),
                )
                for n, c in column.items()
            ],
        )
    name = "Total till date equals the bank transactions (adjustments excluded)"
    if complete:
        checks.equal(
            name,
            [(n, spent.get(n, 0.0), _num(ws.cell(total_row, column[n]).value)) for n in majors],
        )
    else:
        checks.skip(
            name, "only for a report covering every loaded transaction (use --all-transactions)"
        )

    head = next(
        (r for r in range(total_row, ws.max_row + 1) if ws.cell(r, 1).value == "Category"), None
    )
    if head is None:
        return
    end = next(r for r in range(head + 1, ws.max_row + 1) if ws.cell(r, 1).value == "Total")
    roots, parents, children = [], {}, defaultdict(float)
    for row in range(head + 1, end):
        level = ws.row_dimensions[row].outlineLevel or 0
        value = _num(ws.cell(row, 4).value)
        parents[level] = row
        if level:
            children[parents[level - 1]] += value
        else:
            roots.append(row)
    checks.equal(
        "Monthly budget total",
        [
            (heading, sum(_num(ws.cell(r, c).value) for r in roots), _num(ws.cell(end, c).value))
            for heading, c in (("monthly total", 4), ("budget", 6))
        ],
    )
    short = [
        (str(ws.cell(r, 1).value), value, _num(ws.cell(r, 4).value))
        for r, value in children.items()
        if value - _num(ws.cell(r, 4).value) > REPORT_TOLERANCE
    ]
    checks.equal(
        "No category is smaller than the sum of its sub-categories", short or [("all", 0.0, 0.0)]
    )


def check_report(
    path, all_transactions: bool = False, expected: tuple[int, float] | None = None
) -> list[tuple[str, bool | None, str]]:
    """(check, True passed / False failed / None skipped, detail) for a generated report."""
    try:
        wb = openpyxl.load_workbook(path, data_only=True)
    except Exception:  # noqa: BLE001 - messages can echo cell values
        raise BseError("E-FILE-FORMAT", "cannot read workbook") from None
    checks = _Checks()
    majors, spent, credits, dates = _period_tab(wb, checks)
    if expected:  # (count, net amount) of the database transactions for the period
        ws = next(s for s in wb.worksheets if _key(s["A8"].value) == "data mov.")
        listed = [
            _num(ws.cell(r, 6).value)
            for r in range(9, ws.max_row + 1)
            if isinstance(ws.cell(r, 1).value, date)
        ]
        checks.equal(
            "Every database transaction for the period is listed",
            [
                ("number of transactions", expected[0], len(listed)),
                ("net amount", expected[1], sum(listed)),
            ],
        )
    _income_tab(wb, checks, credits, dates)
    _rolling_tab(wb, checks, majors, spent, all_transactions)
    return checks.results
