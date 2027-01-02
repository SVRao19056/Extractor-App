"""The statement period in the title heading of every report tab."""

from __future__ import annotations

import re

from openpyxl.styles import Font

PERIOD = re.compile(r": \d{1,2} \w{3} \d{4} to \d{1,2} \w{3} \d{4}$")


def _shift(ws, rows: int) -> None:
    """Insert or delete the top row; openpyxl does not move merged ranges by itself."""
    merged = [r.bounds for r in ws.merged_cells.ranges if rows > 0 or r.min_row > 1]
    for cells in list(ws.merged_cells.ranges):
        ws.unmerge_cells(str(cells))
    ws.insert_rows(1) if rows > 0 else ws.delete_rows(1)
    for min_col, min_row, max_col, max_row in merged:
        ws.merge_cells(
            start_row=min_row + rows,
            start_column=min_col,
            end_row=max_row + rows,
            end_column=max_col,
        )


def remove_added(ws) -> None:
    """Drop a heading row added by an earlier run, when a report is reused as the template."""
    value = str(ws["A1"].value or "")
    if PERIOD.search(value) and PERIOD.sub("", value) == ws.title:
        _shift(ws, -1)


def write(ws, period: str, has_title: bool) -> None:
    if not has_title:
        _shift(ws, 1)
        ws["A1"] = ws.title
    ws["A1"] = f"{PERIOD.sub('', str(ws['A1'].value or ws.title))}: {period}"
    ws["A1"].data_type = "s"
    ws["A1"].font = Font(bold=True, size=14)
