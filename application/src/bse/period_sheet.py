"""Writes the Conversion Ranges tab and the period (transaction) tab from the database."""
from __future__ import annotations

from copy import copy
from datetime import date

from openpyxl.styles import Alignment

from . import mapping

MONEY = "0.00"


def drop_helper_columns(ws) -> None:
    """Remove columns F to H (unmatched items, ignore list, note): working aids, not report content.

    Unmatched items are reported in their own workbook; the ignore list is kept in the database.
    """
    for merged in list(ws.merged_cells.ranges):
        if merged.max_col >= 6:
            ws.unmerge_cells(str(merged))
    ws.delete_cols(6, 3)
    for letter in "FGH":
        ws.column_dimensions.pop(letter, None)


def write_conversion_ranges(ws, repo) -> None:
    for row in ws.iter_rows(min_row=2, max_col=5):
        for cell in row:
            cell.value = None
    resolve = mapping.resolver(repo)
    for number, (description, vendor, category) in enumerate(mapping.master_rows(repo), start=2):
        # B and C show what applies (keyword rules first); D and E keep the master's own values.
        for col, value in enumerate((description, *resolve(description), vendor, category), start=1):
            mapping.set_text(ws.cell(number, col), value)


def period_rows(repo, date_from: str, date_to: str) -> tuple[list, list]:
    """Statement rows and adjustments with vendor and category resolved at read time."""
    ph = repo.ph
    resolve = mapping.resolver(repo)
    statement = [(movement, value_date, description, *resolve(description, source), amount, balance)
                 for movement, value_date, description, amount, balance, source in repo._execute(
                     "SELECT movement_date,value_date,description,amount_minor,ledger_balance_minor,source "
                     f"FROM statement_transaction WHERE movement_date BETWEEN {ph} AND {ph} "
                     "ORDER BY movement_date,row_no", (date_from, date_to))]
    adjustments = [(end, None, description, *resolve(description), amount, None)
                   for end, description, amount in repo._execute(
                       "SELECT period_end,description,amount_minor FROM period_adjustment "
                       f"WHERE period_end BETWEEN {ph} AND {ph} ORDER BY period_end,row_no", (date_from, date_to))]
    return statement, adjustments


def period_spend(statement: list, adjustments: list, expenses: list, major_of) -> dict:
    """Spend per major category over the whole period, adjustments included."""
    rows = [*statement, *adjustments]
    return {c: round(sum(-r[5] for r in rows if r[5] < 0 and major_of(r[4]) == c) / 100, 2) for c in expenses}


def write_period_sheet(ws, statement: list, adjustments: list, expenses: list, major_of,
                       excluded_categories: set, title: str) -> None:
    # Keep the hand-written notes below the old totals block, to move them under the new one.
    old_totals = next((r for r in range(9, ws.max_row + 1) if ws.cell(r, 1).value == "Totals"), None)
    notes = []
    if old_totals:
        notes = [(c.row - old_totals, c.column, c.value) for row in ws.iter_rows(min_row=old_totals + 3)
                 for c in row if c.value is not None]
    template = [copy(ws.cell(9, c)._style) for c in range(1, 22)]
    for row in ws.iter_rows(min_row=9):
        for cell in row:
            cell.value = None

    heading_style, value_style = copy(ws["G3"]._style), copy(ws["G4"]._style)
    group_style = copy(ws["G2"]._style)
    for merged in list(ws.merged_cells.ranges):
        if merged.min_col >= 7 and merged.min_row <= 7:
            ws.unmerge_cells(str(merged))
    last = 6 + len(expenses)
    for row in ws.iter_rows(min_row=2, max_row=7, min_col=7, max_col=max(last, 17)):
        for cell in row:
            cell.value = None
    ws.cell(2, 7).value = "Expenses"
    ws.cell(2, 7)._style = copy(group_style)
    ws.merge_cells(start_row=2, start_column=7, end_row=2, end_column=last)
    for col, category in enumerate(expenses, start=7):
        ws.cell(3, col)._style = copy(heading_style)
        ws.cell(3, col).value = category
        ws.cell(3, col).alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        for row in range(4, 8):
            ws.cell(row, col)._style = copy(value_style)
    ws["G1"] = "Category Expense Breakdown"
    for row in range(4, 8):
        ws.cell(row, 6).value = None
    # Heading and totals follow the transactions actually selected for this report.
    ws["A1"] = "Expenses for the Period"  # the report adds the dates to every heading
    spent = period_spend(statement, adjustments, expenses, major_of)
    ws.cell(4, 6).value = f"Expenses in the period ({title})"
    ws.cell(4, 6).alignment = Alignment(vertical="center", wrap_text=True)
    for col, category in enumerate(expenses, start=7):
        ws.cell(4, col).value = spent[category]
        ws.cell(4, col).number_format = MONEY
    for row in range(5, 8):
        for col in range(6, last + 1):
            ws.cell(row, col).value = None

    for col in range(11, max(ws.max_column, 10 + len(expenses)) + 1):
        ws.cell(8, col).value = None  # no heading from the template may survive beside the categories
    for col, category in enumerate(expenses, start=11):
        ws.cell(8, col)._style = copy(ws.cell(8, 10)._style)
        ws.cell(8, col).value = category

    totals = [0.0] * len(expenses)
    positive_total = excluded = 0.0
    unmapped: dict[str, float] = {}
    number = 9

    def put(values):
        nonlocal number
        for col, value in enumerate(values, start=1):
            cell = ws.cell(number, col)
            cell._style = copy(template[min(col, len(template)) - 1])
            mapping.set_text(cell, value)
            if col in (6, 9, 10) or (col >= 11 and isinstance(value, float)):
                cell.number_format = MONEY
            elif col <= 2 and isinstance(value, date):
                cell.number_format = "yyyy-mm-dd"
        number += 1

    def entry(row, adjustment=False):
        nonlocal positive_total, excluded
        movement, value_date, description, vendor, category, amount, balance = row
        positive = abs(amount) / 100 if amount < 0 else 0.0
        positive_total += positive
        major = major_of(category)
        details = [positive if positive and major == name else None for name in expenses]
        if mapping.match_key(category) in excluded_categories:
            excluded += positive
        if positive and major is None:
            name = " ".join(str(category or "No category").split())
            unmapped[name] = unmapped.get(name, 0) + positive
        for i, value in enumerate(details):
            totals[i] += value or 0
        put([None if adjustment else date.fromisoformat(movement),
             None if adjustment else date.fromisoformat(value_date), description, vendor or "-", category or "-",
             amount / 100, "Credit AMT" if amount > 0 else "-", None, positive,
             None if balance is None else balance / 100] + ["-" if v is None else v for v in details])

    for row in statement:
        entry(row)
    if adjustments:
        put([None, None, "Adjustments", "-", "-"] + [None] * (5 + len(expenses)))
        for row in adjustments:
            entry(row, adjustment=True)

    totals_row = number
    put(["Totals"] + [None] * 7 + [round(positive_total, 2), None] + [round(t, 2) for t in totals])
    # Shared total leaves out the categories listed in share_exclusion.
    shared = round(positive_total - excluded, 2)
    for offset, label, value in ((1, "Total shared \nexpense", shared),
                                 (2, "Each Share", round(shared / 2, 2))):
        ws.cell(totals_row + offset, 7).value = label
        ws.cell(totals_row + offset, 8).value = value
        ws.cell(totals_row + offset, 8).number_format = MONEY
    for offset, col, value in notes:
        ws.cell(totals_row + offset, col).value = value
    if unmapped:
        start = totals_row + max([2] + [offset for offset, _, _ in notes]) + 2
        ws.cell(start, 3).value = "Spend not in a Major Category"
        for number_, (name, value) in enumerate(sorted(unmapped.items()), start=start + 1):
            mapping.set_text(ws.cell(number_, 3), name)
            ws.cell(number_, 6).value = round(value, 2)
            ws.cell(number_, 6).number_format = MONEY


def period_title(date_from: str, date_to: str) -> str:
    start, end = date.fromisoformat(date_from), date.fromisoformat(date_to)
    if start.year != end.year:
        return f"{start:%b} {start.day} {start.year} to {end:%b} {end.day} {end.year}"
    return f"{start:%b} {start.day} to {end:%b} {end.day}"


def heading_period(date_from: str, date_to: str) -> str:
    """For title headings: always with the year."""
    start, end = date.fromisoformat(date_from), date.fromisoformat(date_to)
    return f"{start.day} {start:%b %Y} to {end.day} {end:%b %Y}"
