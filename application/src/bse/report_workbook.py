from __future__ import annotations

import re
from collections import defaultdict
from datetime import date
from pathlib import Path

import openpyxl
from openpyxl.styles import Border, Font, PatternFill, Side


DARK_GREY = "666666"
LIGHT_GREY = "D9E1F2"
EXPENSE_RED = "FF9999"
INCOME_CYAN = "99FFFF"
WARNING_YELLOW = "FFF2CC"
VARIANCE_GREEN = "C6EFCE"
VARIANCE_RED = "FFC7CE"


def border_all(ws, min_row=1, max_row=None, min_col=1, max_col=None, color=DARK_GREY):
    max_row = max_row or ws.max_row
    max_col = max_col or ws.max_column
    side = Side(style="thin", color=color)
    border = Border(left=side, right=side, top=side, bottom=side)
    for row in ws.iter_rows(min_row=min_row, max_row=max_row, min_col=min_col, max_col=max_col):
        for cell in row:
            cell.border = border


def apply_used_range_borders(wb):
    for ws in wb.worksheets:
        border_all(ws)


def map_category(description: str, amount_minor: int) -> str:
    text = (description or "").upper()
    if amount_minor > 0:
        if "TR-IPS-" in text:
            return "Lucy Deposit"
        if "TRF." in text or "SATIN" in text:
            return "Satin Deposit"
    rules = (
        ("Grocery", ("SUPERMERCADO", "CONTINENTE", "LIDL", "PINGO DOCE", "CELEIRO", "MODELO")),
        ("Transport", ("UBER", "BOLT", "CP ", "ANDANTE", "COMBOIOS")),
        ("Utility", ("VODAFONE", "EDP", "WATER", "INDAQUA", "MEO", "GAS")),
        ("Restaurant", ("RESTAURANT", "EL CORTE", "CAFE", "ARCADIA", "SUSHI", "KFC")),
        ("Health", ("MGEN", "FARMACIA", "PHARMACY", "MEDICAL", "CLINICA")),
        ("Mortgage", ("MORTGAGE", "RENT")),
        ("Tax", ("TAX", "INCOME TAX", "IRS")),
        ("Satin Expense", ("SATIN", "SPOTIFY", "ZARA")),
        ("US Related", ("TELLO", "US", "TELL")),
        ("Entertainment", ("ENTERTAINMENT", "YOGA", "HALLOWEEN")),
    )
    for category, markers in rules:
        if any(marker in text for marker in markers):
            return category
    return "Uncategorized"


def create_report(database_path: str | Path, template_path: str | Path, output_path: str | Path) -> Path:
    import sqlite3

    template_path = Path(template_path)
    output_path = Path(output_path)
    wb = openpyxl.load_workbook(template_path)
    if "Budget Link" in wb.sheetnames:
        del wb["Budget Link"]

    con = sqlite3.connect(database_path)
    con.row_factory = sqlite3.Row
    totals = defaultdict(lambda: defaultdict(float))
    income_headers = {"Lucy Deposit", "Satin Deposit"}
    for row in con.execute(
        "SELECT movement_date, description, amount_minor FROM statement_transaction "
        "ORDER BY movement_date"
    ):
        month = str(row["movement_date"])[:7]
        amount = row["amount_minor"]
        category = map_category(row["description"], amount)
        if amount > 0:
            if category in income_headers:
                totals[month][category] += amount / 100
        elif amount < 0:
            if category not in income_headers:
                totals[month][category] += abs(amount) / 100

    headers = [
        "Utility", "Mortgage", "Health", "Transport", "Grocery", "Restaurant",
        "Tax", "Satin Expense", "US Related", "Entertainment",
        "Lucy Deposit", "Satin Deposit",
    ]
    def normalize_category(value):
        return " ".join(str(value or "").replace("\n", " ").split()).casefold()

    header_lookup = {normalize_category(header): header for header in headers}
    category_layout = [(header, 2 if header in income_headers else 3) for header in headers]
    start_columns = {}
    next_col = 2
    for header, width in category_layout:
        start_columns[header] = next_col
        next_col += width
    last_col = next_col - 1
    ws = wb["Rolling Income Expenditure"]
    for merged in list(ws.merged_cells.ranges):
        ws.unmerge_cells(str(merged))
    for row in ws.iter_rows():
        for cell in row:
            cell.value = None

    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=last_col)
    ws["A1"] = "Summarized Annual until current statement"
    ws["A1"].font = Font(bold=True, size=14)
    ws.merge_cells(start_row=2, start_column=2, end_row=2, end_column=last_col)
    ws["B2"] = "Income and Expenditure"
    ws["A4"] = "Period"
    for header, width in category_layout:
        start_col = start_columns[header]
        ws.merge_cells(start_row=3, start_column=start_col, end_row=3, end_column=start_col + width - 1)
        ws.cell(3, start_col).value = header
        ws.cell(3, start_col).alignment = openpyxl.styles.Alignment(horizontal="center", vertical="center")
        ws.cell(3, start_col).font = Font(bold=True)
        ws.cell(4, start_col).value = "Current"
        if header not in income_headers:
            ws.cell(4, start_col + 1).value = "Budgeted"
        ws.cell(4, start_col + (1 if header in income_headers else 2)).value = "YTD"
        for col in range(start_col, start_col + width):
            ws.cell(4, col).alignment = openpyxl.styles.Alignment(horizontal="center", vertical="center")
            ws.cell(4, col).font = Font(bold=True)

    budget_rows = con.execute(
        "SELECT major_category, amount_per_frequency_minor, payment_frequency "
        "FROM budget_item WHERE active=1"
    ).fetchall()
    monthly_budget = defaultdict(float)
    for row in budget_rows:
        category = header_lookup.get(normalize_category(row["major_category"]))
        if category is None:
            continue
        if row["payment_frequency"] == "Weekly":
            monthly_budget[category] += row["amount_per_frequency_minor"] / 100 * 52 / 12
        elif row["payment_frequency"] == "Yearly":
            monthly_budget[category] += row["amount_per_frequency_minor"] / 100 / 12
        elif row["payment_frequency"] == "Bi-Yearly":
            monthly_budget[category] += row["amount_per_frequency_minor"] / 100 / 6
        elif row["payment_frequency"] == "Quarterly":
            monthly_budget[category] += row["amount_per_frequency_minor"] / 100 / 3
        else:
            monthly_budget[category] += row["amount_per_frequency_minor"] / 100

    cumulative_expense = defaultdict(float)
    cumulative_budget = defaultdict(float)
    months = sorted(totals)
    latest_month = max(months) if months else None
    for index, month in enumerate(months, start=5):
        parsed = date.fromisoformat(month + "-01")
        ws.cell(index, 1).value = (
            f"Current month ({parsed.strftime('%b')})" if month == latest_month
            else parsed.strftime("%B")
        )
        for header in headers:
            start_col = start_columns[header]
            width = 2 if header in income_headers else 3
            expense = totals[month].get(header, 0)
            if header in income_headers:
                cumulative_expense[header] += expense
                ytd_remaining = cumulative_expense[header]
                current_remaining = None
            else:
                current_remaining = monthly_budget.get(header, 0) - expense
                cumulative_expense[header] += expense
                cumulative_budget[header] += monthly_budget.get(header, 0)
                ytd_remaining = cumulative_budget[header] - cumulative_expense[header]
            ws.cell(index, start_col).value = expense
            if header not in income_headers:
                ws.cell(index, start_col + 1).value = current_remaining
                ws.cell(index, start_col + 2).value = ytd_remaining
            ws.cell(index, start_col + width - 1).value = ytd_remaining
            for col in range(start_col + 1, start_col + width):
                ws.cell(index, col).fill = PatternFill(
                    "solid",
                    fgColor=VARIANCE_GREEN if ws.cell(index, col).value >= 0 else VARIANCE_RED,
                )

    budget_row = 5 + len(months)
    ws.cell(budget_row, 1).value = "Monthly budget"
    for header in headers:
        start_col = start_columns[header]
        if header in income_headers:
            ws.cell(budget_row, start_col).value = None
            ws.cell(budget_row, start_col + 1).value = None
        else:
            ws.cell(budget_row, start_col).value = monthly_budget.get(header, 0)
            ws.cell(budget_row, start_col + 1).value = 0
            ws.cell(budget_row, start_col + 2).value = monthly_budget.get(header, 0)
            for col in (start_col + 1, start_col + 2):
                ws.cell(budget_row, col).fill = PatternFill(
                    "solid",
                    fgColor=VARIANCE_GREEN if ws.cell(budget_row, col).value >= 0 else VARIANCE_RED,
                )

    ytd_row = budget_row + 1
    ws.cell(ytd_row, 1).value = "Total till date"
    for header in headers:
        start_col = start_columns[header]
        if header in income_headers:
            ws.cell(ytd_row, start_col).value = cumulative_expense[header]
            ws.cell(ytd_row, start_col + 1).value = cumulative_expense[header]
        else:
            ytd_expense = cumulative_expense[header]
            ytd_budget = cumulative_budget[header]
            ytd_remaining = ytd_budget - ytd_expense
            ws.cell(ytd_row, start_col).value = ytd_expense
            ws.cell(ytd_row, start_col + 1).value = ytd_remaining
            ws.cell(ytd_row, start_col + 2).value = ytd_remaining
            for col in (start_col + 1, start_col + 2):
                ws.cell(ytd_row, col).fill = PatternFill(
                    "solid",
                    fgColor=VARIANCE_GREEN if ytd_remaining >= 0 else VARIANCE_RED,
                )

    currency_format = '[$€-2]#,##0.00;[Red]-[$€-2]#,##0.00'
    for row in range(5, ytd_row + 1):
        for col in range(2, ws.max_column + 1):
            ws.cell(row, col).number_format = currency_format

    # Reports are materialized values: no spreadsheet formulas are required for
    # generated summaries or supporting-period views.
    for sheet in wb.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                if cell.data_type == "f" or (isinstance(cell.value, str) and cell.value.startswith("=")):
                    cell.value = None

    # Remove the conversion-table annotation block shown in the legacy workbook.
    if "Conversion Ranges" in wb.sheetnames:
        conversion = wb["Conversion Ranges"]
        for row in conversion.iter_rows(min_row=1, max_row=8, min_col=6, max_col=8):
            for cell in row:
                cell.value = None

    apply_used_range_borders(wb)
    rolling_widths = {
        "A": 16.88, "B": 12.63, "C": 9.5, "D": 8.25, "E": 9.25, "F": 9.13,
        "G": 8.63, "H": 9.88, "I": 9.13, "J": 8.25, "K": 7.38, "L": 8.75,
        "M": 9.0, "N": 9.38, "O": 9.88, "P": 9.5, "Q": 10.0, "R": 9.0,
        "S": 9.25, "T": 10.25, "U": 9.63, "V": 10.25, "W": 11.13,
    }
    rolling = wb["Rolling Income Expenditure"]
    for column, width in rolling_widths.items():
        rolling.column_dimensions[column].width = width
    for column_index in range(24, rolling.max_column + 1):
        from openpyxl.utils import get_column_letter
        rolling.column_dimensions[get_column_letter(column_index)].width = 9.5
    wb.calculation.fullCalcOnLoad = True
    wb.calculation.forceFullCalc = True
    wb.calculation.calcMode = "auto"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(output_path)
    con.close()
    return output_path
