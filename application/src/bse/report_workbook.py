from __future__ import annotations

from collections import defaultdict
from datetime import date
from pathlib import Path

import openpyxl
from openpyxl.formatting.formatting import ConditionalFormattingList
from openpyxl.styles import Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from . import budget, mapping, period_sheet, summary
from .persistence.sqlite import SqliteRepository


DARK_GREY = "666666"
LIGHT_GREY = "D9E1F2"
EXPENSE_RED = "FF9999"
INCOME_CYAN = "99FFFF"
WARNING_YELLOW = "FFF2CC"
VARIANCE_GREEN = "C6EFCE"
VARIANCE_RED = "FFC7CE"
EURO = '[$€-2]#,##0.00'
DOLLAR = '[$$-409]#,##0.00'
SIGNED_EURO = '[$€-2]#,##0.00;[Red]-[$€-2]#,##0.00'


def border_all(ws, min_row=1, max_row=None, min_col=1, max_col=None, color=DARK_GREY):
    max_row = max_row or ws.max_row
    max_col = max_col or ws.max_column
    side = Side(style="thin", color=color)
    border = Border(left=side, right=side, top=side, bottom=side)
    for row in ws.iter_rows(min_row=min_row, max_row=max_row, min_col=min_col, max_col=max_col):
        for cell in row:
            cell.border = border


def apply_used_range_borders(wb, skip=()):
    for ws in wb.worksheets:
        if ws.title not in skip:
            border_all(ws)


def normalize_category(value) -> str:
    return " ".join(str(value or "").split()).casefold()


def _write_budget_tree(ws, top: int, nodes: list[dict]) -> None:
    """Major categories with their totals; lower levels are collapsed row groups (an accordion).

    The [+]/[-] buttons beside the major category rows open and close them.
    """
    ws.sheet_properties.outlinePr.summaryBelow = False  # the button sits on the parent row
    parents = {node["parent_id"] for node in nodes}
    ws.cell(top, 1).value = "Monthly budget"
    ws.cell(top, 1).font = Font(bold=True, size=12)
    headings = ("Category", "Monthly Total (€)", "Monthly Budget (€)", "Monthly Budget ($)")
    columns = (1, 4, 6, 8)  # each spans two table columns after the first

    def line(row, values, bold=False, depth=0):
        for position, (column, value) in enumerate(zip(columns, values)):
            cell = ws.cell(row, column)
            mapping.set_text(cell, value)
            cell.font = Font(bold=bold)
            if isinstance(value, (int, float)):
                cell.number_format = DOLLAR if position == 3 else EURO
            ws.merge_cells(start_row=row, start_column=column, end_row=row,
                           end_column=column + (2 if column == 1 else 1))
        ws.cell(row, 1).alignment = openpyxl.styles.Alignment(indent=depth * 2)

    line(top + 1, headings, True)
    row = top + 2
    for node in nodes:
        line(row, (node["name"], node["monthly"], node["budget"], node["budget_dollars"]),
             not node["depth"], node["depth"])
        dimension = ws.row_dimensions[row]
        if node["depth"]:
            dimension.outlineLevel = min(node["depth"], 7)
            dimension.hidden = True
        if node["id"] in parents:
            dimension.collapsed = True
        row += 1
    roots = [n for n in nodes if not n["depth"]]
    line(row, ("Total", sum(n["monthly"] for n in roots), sum(n["budget"] for n in roots),
               None if any(n["budget_dollars"] is None for n in roots)
               else sum(n["budget_dollars"] for n in roots)), True)


def _write_categories(ws, nodes: list[dict]) -> None:
    """The Categories tab, regenerated from the tree: majors, then each category with its parent."""
    for merged in list(ws.merged_cells.ranges):
        ws.unmerge_cells(str(merged))
    ws.delete_rows(1, ws.max_row)
    ws.append(["Major Category", "Minor Category", "Parent Major Category"])
    names = {node["id"]: node["name"] for node in nodes}
    majors = [node["name"] for node in nodes if not node["depth"]]
    children = [(node["name"], names[node["parent_id"]]) for node in nodes if node["depth"]]
    for index in range(max(len(majors), len(children))):
        values = (majors[index] if index < len(majors) else None,
                  *(children[index] if index < len(children) else (None, None)))
        for column, value in enumerate(values, start=1):
            mapping.set_text(ws.cell(index + 2, column), value)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for column in "ABC":
        ws.column_dimensions[column].width = 28


def _write_breakdown(ws, categories) -> None:
    for merged in list(ws.merged_cells.ranges):
        ws.unmerge_cells(str(merged))
    for row in ws.iter_rows():
        for cell in row:
            cell.value = None
    ws["A1"] = "Category Expense Breakdown"
    ws["A1"].font = Font(bold=True, size=14)
    ws.merge_cells("A1:G1")
    headings = ["Major Category", "Monthly Total (€)", "Yearly Total (€)", "Monthly Total ($)",
                "% of Budget", "Daily Budget (€)", "Shared Budget (€)"]
    for column, heading in enumerate(headings, start=1):
        cell = ws.cell(3, column)
        cell.value = heading
        cell.font = Font(bold=True)
        cell.alignment = openpyxl.styles.Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.column_dimensions[openpyxl.utils.get_column_letter(column)].width = 18
    base = sum(r["monthly"] for r in categories)
    for number, row in enumerate(categories, start=4):
        monthly = row["monthly"]
        values = [(row["major"], "General"), (monthly, EURO), (monthly * 12, EURO),
                  (row["dollars"], DOLLAR),
                  (monthly / base if base else None, "0.0%"), (monthly * 12 / 365, EURO),
                  (row["shared"], EURO)]
        for column, (value, number_format) in enumerate(values, start=1):
            mapping.set_text(ws.cell(number, column), value)
            ws.cell(number, column).number_format = number_format


def _write_income(wb, repo, date_to: str) -> None:
    """The 'Income Deposited' tab: every deposit up to the end of the period."""
    if "Income Deposited" in wb.sheetnames:
        del wb["Income Deposited"]
    ws = wb.create_sheet("Income Deposited")
    ws.append(["Date", "Description", "Category", "Amount (€)"])
    resolve = mapping.resolver(repo)
    rows = repo._execute(
        f"SELECT movement_date,description,amount_minor FROM income_deposited "
        f"WHERE movement_date<={repo.ph} ORDER BY movement_date,transaction_id", (date_to,))
    for number, (day, description, amount) in enumerate(rows, start=2):
        for column, value in enumerate((day, description, resolve(description)[1] or "-", amount / 100), start=1):
            mapping.set_text(ws.cell(number, column), value)
        ws.cell(number, 4).number_format = EURO
    total = len(rows) + 2
    ws.cell(total, 1).value = "Total"
    ws.cell(total, 4).value = sum(r[2] for r in rows) / 100
    ws.cell(total, 4).number_format = EURO
    for cell in (*ws[1], *ws[total]):
        cell.font = Font(bold=True)
    for column, width in zip("ABCD", (14, 40, 22, 16)):
        ws.column_dimensions[column].width = width


def _write_rolling(ws, data: dict) -> None:
    """Draw the table from scratch, so that no column or colour survives from the template."""
    for merged in list(ws.merged_cells.ranges):
        ws.unmerge_cells(str(merged))
    ws.delete_rows(1, ws.max_row)
    ws.row_dimensions.clear()  # no grouping or hidden rows may survive from the template
    ws.conditional_formatting = ConditionalFormattingList()
    columns = data["columns"]
    last = 1 + 2 * len(columns)
    centre = openpyxl.styles.Alignment(horizontal="center", vertical="center", wrap_text=True)

    def heading(row, column, value, width=1, fill=LIGHT_GREY):
        cell = ws.cell(row, column)
        mapping.set_text(cell, value)
        cell.font = Font(bold=True)
        cell.alignment = centre
        cell.fill = PatternFill("solid", fgColor=fill)
        if width > 1:
            ws.merge_cells(start_row=row, start_column=column, end_row=row, end_column=column + width - 1)

    ws.cell(1, 1).value = "Summarized Annual until current statement"
    ws.cell(1, 1).font = Font(bold=True, size=14)
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=last)
    heading(2, 2, "Expenditure", last - 1, EXPENSE_RED)
    ws.cell(4, 1).value = "Period"
    for index, name in enumerate(columns):
        start = 2 + 2 * index
        heading(3, start, name, 2)
        heading(4, start, "Current")
        heading(4, start + 1, "YTD")

    def values_row(row, label, values):
        ws.cell(row, 1).value = label
        for index, name in enumerate(columns):
            for offset, key in enumerate(("current", "ytd")):
                cell = ws.cell(row, 2 + 2 * index + offset)
                cell.value = values[name][key]
                cell.number_format = SIGNED_EURO
                if key == "ytd":
                    cell.fill = PatternFill("solid", fgColor=VARIANCE_GREEN if values[name][key] >= 0
                                            else VARIANCE_RED)

    row = 5
    for index, month in enumerate(data["months"]):
        parsed = date.fromisoformat(month["month"] + "-01")
        latest = index == len(data["months"]) - 1
        values_row(row, f"Current month ({parsed:%b})" if latest else f"{parsed:%B}", month["values"])
        row += 1
    values_row(row, "Total till date", data["totals"])

    _write_budget_tree(ws, max(11, row + 2), data["budget_tree"])
    if data["unmapped"]:
        start = ws.max_row + 2
        ws.cell(start, 1).value = "Spend not in a Major Category"
        ws.cell(start, 1).font = Font(bold=True)
        for number, (name, value) in enumerate(data["unmapped"].items(), start=start + 1):
            mapping.set_text(ws.cell(number, 1), name)
            ws.cell(number, 6).value = value
            ws.cell(number, 6).number_format = EURO
    ws.column_dimensions["A"].width = 24
    for column in range(2, max(last, 7) + 1):
        ws.column_dimensions[get_column_letter(column)].width = 14


def _write_database_tabs(wb, period_ws, database_path, date_from, date_to,
                         unmatched_path) -> tuple[str, ...]:
    """Fill the master and transaction tabs. Returns tabs whose template styling must be kept."""
    repo = SqliteRepository(str(database_path))
    repo.connect()
    try:
        if not mapping.master_rows(repo):
            return ()
        if not (date_from and date_to):  # default: the most recently loaded statement
            latest = repo._execute(
                "SELECT s.period_from, s.period_to FROM statement s JOIN extract_run r ON r.run_id=s.run_id "
                "ORDER BY s.period_to DESC, r.started_at DESC LIMIT 1")
            if latest:
                date_from, date_to = date_from or latest[0][0], date_to or latest[0][1]
        date_from, date_to = date_from or "0000-01-01", date_to or "9999-12-31"
        new, incomplete = mapping.unmatched(repo, date_from, date_to)
        keep = []
        if "Conversion Ranges" in wb.sheetnames:
            period_sheet.write_conversion_ranges(wb["Conversion Ranges"], repo, new)
            keep.append("Conversion Ranges")
        statement, adjustments = period_sheet.period_rows(repo, date_from, date_to)
        if period_ws is not None and statement:
            period_sheet.write_period_sheet(period_ws, statement, adjustments,
                                            budget.major_categories(repo), budget.rollup(repo),
                                            {mapping.match_key(r[0]) for r in repo._execute(
                                                "SELECT category FROM share_exclusion")})
            period_ws.title = period_sheet.period_title(statement[0][0], statement[-1][0])
        _write_income(wb, repo, date_to)
        if unmatched_path and incomplete:
            mapping.write_unmatched(repo, incomplete, Path(unmatched_path))
        return tuple(keep)
    finally:
        repo.close()


def create_report(database_path: str | Path, template_path: str | Path, output_path: str | Path,
                  date_from: str | None = None, date_to: str | None = None,
                  unmatched_path: str | Path | None = None, plan: str | None = None) -> Path:
    template_path = Path(template_path)
    output_path = Path(output_path)
    wb = openpyxl.load_workbook(template_path)
    period_ws = mapping.find_period_sheet(wb)  # before formulas are cleared
    if "Budget Link" in wb.sheetnames:
        del wb["Budget Link"]

    repo = SqliteRepository(str(database_path))
    repo.connect()
    try:
        data = summary.rolling_summary(repo, plan)
    finally:
        repo.close()
    categories = data["budgets"]
    _write_rolling(wb["Rolling Income Expenditure"], data)
    if "Categories" in wb.sheetnames:
        _write_categories(wb["Categories"], data["budget_tree"])

    # Reports are materialized values: no spreadsheet formulas are required for
    # generated summaries or supporting-period views.
    for sheet in wb.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                if cell.data_type == "f" or (isinstance(cell.value, str) and cell.value.startswith("=")):
                    cell.value = None

    keep_style = _write_database_tabs(wb, period_ws, database_path,
                                      date_from, date_to, unmatched_path)
    apply_used_range_borders(wb, skip=keep_style)
    if "Category Expense Breakdown" not in wb.sheetnames:
        breakdown = wb.create_sheet("Category Expense Breakdown")
    else:
        breakdown = wb["Category Expense Breakdown"]
    breakdown.sheet_view.showGridLines = False
    breakdown["A1"] = "Category Expense Breakdown"
    breakdown.merge_cells("A1:H1")
    breakdown["A1"].font = Font(bold=True, size=14)
    _write_breakdown(breakdown, categories)
    border_all(breakdown)
    wb.calculation.fullCalcOnLoad = True
    wb.calculation.forceFullCalc = True
    wb.calculation.calcMode = "auto"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(output_path)
    return output_path
