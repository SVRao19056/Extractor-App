from __future__ import annotations

from datetime import date
from pathlib import Path

import openpyxl
from openpyxl.formatting.formatting import ConditionalFormattingList
from openpyxl.styles import Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from . import budget, headings, history, mapping, period_sheet, summary
from .errors import BseError
from .persistence.sqlite import SqliteRepository
from .report_check import check_report

DARK_GREY = "666666"
LIGHT_GREY = "D9E1F2"
EXPENSE_RED = "FF9999"
INCOME_CYAN = "99FFFF"
WARNING_YELLOW = "FFF2CC"
VARIANCE_GREEN = "C6EFCE"
VARIANCE_RED = "FFC7CE"
EURO = "[$€-2]#,##0.00"
DOLLAR = "[$$-409]#,##0.00"
SIGNED_EURO = "[$€-2]#,##0.00;[Red]-[$€-2]#,##0.00"
INDENT_COLUMNS = 3  # Number of indentation levels represented by the report depth.
CURRENCY_COLUMN_INDEX = 3  # Column index identifying the dollar-formatted report value.
REPORT_OPTION_ARG_INDEX = 0  # Position of first optional report argument.
REPORT_OPTION_PAIR_INDEX = 1  # Position of second optional report argument.
REPORT_OPTION_UNMATCHED_INDEX = 2  # Position of unmatched report argument.
REPORT_OPTION_PLAN_INDEX = 3  # Position of plan argument.
REPORT_OPTION_SOURCES_INDEX = 4  # Position of sources argument.
REPORT_OPTION_BUDGET_INDEX = 5  # Position of current-budget argument.
REPORT_OPTION_COUNT = 6  # Number of legacy report options.


def border_all(ws, *args, **options):
    min_row = args[REPORT_OPTION_ARG_INDEX] if args else options.get("min_row", 1)
    max_row = (
        args[REPORT_OPTION_PAIR_INDEX]
        if len(args) > REPORT_OPTION_PAIR_INDEX
        else options.get("max_row")
    )
    min_col = (
        args[REPORT_OPTION_UNMATCHED_INDEX]
        if len(args) > REPORT_OPTION_UNMATCHED_INDEX
        else options.get("min_col", 1)
    )
    max_col = (
        args[REPORT_OPTION_PLAN_INDEX]
        if len(args) > REPORT_OPTION_PLAN_INDEX
        else options.get("max_col")
    )
    color = (
        args[REPORT_OPTION_SOURCES_INDEX]
        if len(args) > REPORT_OPTION_SOURCES_INDEX
        else options.get("color", DARK_GREY)
    )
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
        for position, (column, value) in enumerate(zip(columns, values, strict=False)):
            cell = ws.cell(row, column)
            mapping.set_text(cell, value)
            cell.font = Font(bold=bold)
            if isinstance(value, (int, float)):
                cell.number_format = DOLLAR if position == CURRENCY_COLUMN_INDEX else EURO
            ws.merge_cells(
                start_row=row,
                start_column=column,
                end_row=row,
                end_column=column + (2 if column == 1 else 1),
            )
        ws.cell(row, 1).alignment = openpyxl.styles.Alignment(indent=depth * INDENT_COLUMNS)

    line(top + 1, headings, True)
    row = top + 2
    for node in nodes:
        line(
            row,
            (node["name"], node["monthly"], node["budget"], node["budget_dollars"]),
            not node["depth"],
            node["depth"],
        )
        dimension = ws.row_dimensions[row]
        if node["depth"]:
            dimension.outlineLevel = min(node["depth"], 7)
            dimension.hidden = True
        if node["id"] in parents:
            dimension.collapsed = True
        row += 1
    roots = [n for n in nodes if not n["depth"]]
    line(
        row,
        (
            "Total",
            sum(n["monthly"] for n in roots),
            sum(n["budget"] for n in roots),
            None
            if any(n["budget_dollars"] is None for n in roots)
            else sum(n["budget_dollars"] for n in roots),
        ),
        True,
    )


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
        values = (
            majors[index] if index < len(majors) else None,
            *(children[index] if index < len(children) else (None, None)),
        )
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
    headings = [
        "Major Category",
        "Monthly Total (€)",
        "Yearly Total (€)",
        "Monthly Total ($)",
        "% of Budget",
        "Daily Budget (€)",
        "Shared Budget (€)",
    ]
    for column, heading in enumerate(headings, start=1):
        cell = ws.cell(3, column)
        cell.value = heading
        cell.font = Font(bold=True)
        cell.alignment = openpyxl.styles.Alignment(
            horizontal="center", vertical="center", wrap_text=True
        )
        ws.column_dimensions[openpyxl.utils.get_column_letter(column)].width = 18
    base = sum(r["monthly"] for r in categories)
    for number, row in enumerate(categories, start=4):
        monthly = row["monthly"]
        values = [
            (row["major"], "General"),
            (monthly, EURO),
            (monthly * 12, EURO),
            (row["dollars"], DOLLAR),
            (monthly / base if base else None, "0.0%"),
            (monthly * 12 / 365, EURO),
            (row["shared"], EURO),
        ]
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
        "SELECT i.movement_date,i.description,i.amount_minor,t.source FROM income_deposited i "
        "JOIN statement_transaction t ON t.transaction_id=i.transaction_id "
        f"WHERE i.movement_date<={repo.ph} ORDER BY i.movement_date,i.transaction_id",
        (date_to,),
    )
    for number, (day, description, amount, source) in enumerate(rows, start=2):
        for column, value in enumerate(
            (day, description, resolve(description, source)[1] or "-", amount / 100), start=1
        ):
            mapping.set_text(ws.cell(number, column), value)
        ws.cell(number, 4).number_format = EURO
    total = len(rows) + 2
    ws.cell(total, 1).value = "Total"
    ws.cell(total, 4).value = sum(r[2] for r in rows) / 100
    ws.cell(total, 4).number_format = EURO
    for cell in (*ws[1], *ws[total]):
        cell.font = Font(bold=True)
    for column, width in zip("ABCD", (14, 40, 22, 16), strict=False):
        ws.column_dimensions[column].width = width


def _write_budget_history(wb, data: dict, past, database_path) -> None:
    """Per month: the version that applied, budgeted and actual figures; then what each version changed."""
    title = "Budget History"
    if title in wb.sheetnames:
        del wb[title]
    ws = wb.create_sheet(title)
    ws.append(
        [
            "Month",
            "Budget Version",
            "Effective From",
            "Budgeted Expense (€)",
            "Actual Expense (€)",
            "Difference (€)",
            "Budgeted Income (as entered)",
            "Deposits (€)",
        ]
    )
    repo = SqliteRepository(str(database_path))
    repo.connect()
    try:
        used = {}
        for month in data["months"]:
            key = month["month"]
            info = past.month(key)
            version = info["version"]
            used[version["version_id"]] = version
            flows = repo._execute(
                "SELECT COALESCE(SUM(CASE WHEN amount_minor<0 THEN -amount_minor ELSE 0 END),0),"
                "COALESCE(SUM(CASE WHEN amount_minor>0 THEN amount_minor ELSE 0 END),0) "
                "FROM statement_transaction WHERE movement_date BETWEEN ? AND ?",
                (f"{key}-01", history._month_end(key, past.end)),
            )[0]
            planned = round(sum(info["budgets"].values()), 2)
            ws.append(
                [
                    key,
                    version["version_id"],
                    "start"
                    if version["effective_from"] == history.START
                    else version["effective_from"],
                    planned,
                    flows[0] / 100,
                    round(planned - flows[0] / 100, 2),
                    info["income"],
                    flows[1] / 100,
                ]
            )
            for column in (4, 5, 6, 8):
                ws.cell(ws.max_row, column).number_format = EURO
        ws.append([])
        ws.append(["Version", "Recorded (UTC)", "Reason", "Entry", "Change", "Before", "After"])
        heading = ws.max_row
        for version_id, version in used.items():
            if version["effective_from"] == history.START:
                ws.append(
                    [
                        version_id,
                        version["created_at"][:19],
                        version["reason"],
                        "first recorded budget",
                    ]
                )
                continue
            for change in history.changes_of(repo, version_id):
                name, before, after = history.describe(change)
                ws.append([version_id, version["created_at"][:19], version["reason"]])
                for column, value in enumerate((name, change["operation"], before, after), start=4):
                    mapping.set_text(ws.cell(ws.max_row, column), value)
    finally:
        repo.close()
    for cell in (*ws[1], *ws[heading]):
        cell.font = Font(bold=True)
    for column, width in zip("ABCDEFGH", (24, 26, 18, 44, 20, 22, 28, 22), strict=False):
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
            ws.merge_cells(
                start_row=row, start_column=column, end_row=row, end_column=column + width - 1
            )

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
                    cell.fill = PatternFill(
                        "solid", fgColor=VARIANCE_GREEN if values[name][key] >= 0 else VARIANCE_RED
                    )

    row = 5
    for index, month in enumerate(data["months"]):
        parsed = date.fromisoformat(month["month"] + "-01")
        latest = index == len(data["months"]) - 1
        values_row(
            row, f"Current month ({parsed:%b})" if latest else f"{parsed:%B}", month["values"]
        )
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


def _report_range(repo, date_from, date_to) -> tuple[str, str, str, str]:
    """(select from, select to, shown from, shown to). Entered dates are the source of truth;
    without them the latest statement is selected and its first and last transaction are shown."""
    entered_from, entered_to = date_from, date_to
    if not (date_from and date_to):
        latest = repo._execute(
            "SELECT s.period_from, s.period_to FROM statement s JOIN extract_run r ON r.run_id=s.run_id "
            f"WHERE s.period_from<={repo.ph} ORDER BY s.period_to DESC, r.started_at DESC LIMIT 1",
            (date_to or "9999-12-31",),
        )
        if latest:
            date_from = date_from or latest[0][0]
            date_to = date_to or (latest[0][1] if latest[0][1] >= date_from else "9999-12-31")
    date_from, date_to = date_from or "0000-01-01", date_to or "9999-12-31"
    first, last = repo._execute(
        f"SELECT MIN(movement_date), MAX(movement_date) FROM statement_transaction "
        f"WHERE movement_date BETWEEN {repo.ph} AND {repo.ph}",
        (date_from, date_to),
    )[0]
    shown_from, shown_to = entered_from or first, entered_to or last
    if bool(entered_from) != bool(entered_to) and not first:
        raise BseError(
            "E-CFG-NOT-ALLOWED", "no transactions for that date: give both --from and --to"
        )
    if shown_from and shown_to and shown_from > shown_to:
        raise BseError("E-CFG-NOT-ALLOWED", "report start date is after the end date")
    return date_from, date_to, shown_from, shown_to


def _write_original(wb, repo, date_from: str, date_to: str, sources: dict):
    """The transactions as stored, in place of the bank-named tab of the template."""
    # A raw statement tab is recognised by its column heading, so no bank name is needed here.
    period_ws = mapping.find_period_sheet(wb)
    old = [
        ws
        for ws in wb.worksheets
        if ws.title == "Original Transactions"
        or (
            ws is not period_ws
            and any(
                str(ws.cell(row, 1).value or "").strip().casefold() == "data mov."
                for row in range(1, 11)
            )
        )
    ]
    position = wb.index(old[0]) if old else len(wb.worksheets)
    for ws in old:
        wb.remove(ws)
    ws = wb.create_sheet("Original Transactions", position)
    ws.append(["Original Transactions"])
    ws.append(["Data Mov.", "Data Valor", "Description", "Amount (€)", "Balance (€)", "Source"])
    rows = repo._execute(
        "SELECT movement_date,value_date,description,amount_minor,ledger_balance_minor,source "
        f"FROM statement_transaction WHERE movement_date BETWEEN {repo.ph} AND {repo.ph} "
        "ORDER BY movement_date,transaction_id",
        (date_from, date_to),
    )
    for number, (day, value_day, description, amount, balance, source) in enumerate(rows, start=3):
        values = (
            day,
            value_day,
            description,
            amount / 100,
            balance / 100,
            sources.get(source, "Unknown" if source else "Not set"),
        )
        for column, value in enumerate(values, start=1):
            mapping.set_text(ws.cell(number, column), value)
        for column in (4, 5):
            ws.cell(number, column).number_format = EURO
    for cell in ws[2]:
        cell.font = Font(bold=True)
    for column, width in zip("ABCDEF", (14, 14, 48, 14, 14, 18), strict=False):
        ws.column_dimensions[column].width = width
    return ws


def _write_database_tabs(wb, period_ws, repo, *args) -> tuple[str, ...]:
    """Fill the master and transaction tabs. Returns tabs whose template styling must be kept."""
    date_from, date_to, shown_from, shown_to, unmatched_path = args
    _, incomplete = mapping.unmatched(repo, date_from, date_to)
    keep = []
    # Without a vendor master that tab is left as it is; the transaction tab is still written.
    if "Conversion Ranges" in wb.sheetnames:
        period_sheet.drop_helper_columns(wb["Conversion Ranges"])
    if "Conversion Ranges" in wb.sheetnames and mapping.master_rows(repo):
        period_sheet.write_conversion_ranges(wb["Conversion Ranges"], repo)
        keep.append("Conversion Ranges")
    statement, adjustments = period_sheet.period_rows(repo, date_from, date_to)
    if period_ws is not None and shown_from and shown_to:
        title = period_sheet.period_title(shown_from, shown_to)
        period_sheet.write_period_sheet(
            period_ws,
            statement,
            adjustments,
            budget.major_categories(repo),
            budget.rollup(repo),
            {
                mapping.match_key(r[0])
                for r in repo._execute("SELECT category FROM share_exclusion")
            },
            title,
        )
        period_ws.title = title
    _write_income(wb, repo, date_to)
    if unmatched_path and incomplete:
        mapping.write_unmatched(repo, incomplete, Path(unmatched_path))
    return tuple(keep)


def create_verified_report(
    database_path, template_path, output_path, *args, **options
) -> tuple[Path, list]:
    """Create a report and reconcile it. A report that fails is renamed '<name>-FAILED.xlsx'.

    Returns (path of the file, check results). The caller may report success only when no result is False.
    """
    date_from = (
        args[REPORT_OPTION_ARG_INDEX]
        if len(args) > REPORT_OPTION_ARG_INDEX
        else options.get("date_from")
    )
    date_to = (
        args[REPORT_OPTION_PAIR_INDEX]
        if len(args) > REPORT_OPTION_PAIR_INDEX
        else options.get("date_to")
    )
    unmatched_path = (
        args[REPORT_OPTION_UNMATCHED_INDEX]
        if len(args) > REPORT_OPTION_UNMATCHED_INDEX
        else options.get("unmatched_path")
    )
    plan = (
        args[REPORT_OPTION_PLAN_INDEX]
        if len(args) > REPORT_OPTION_PLAN_INDEX
        else options.get("plan")
    )
    sources = (
        args[REPORT_OPTION_SOURCES_INDEX]
        if len(args) > REPORT_OPTION_SOURCES_INDEX
        else options.get("sources")
    )
    current_budget = (
        args[REPORT_OPTION_BUDGET_INDEX]
        if len(args) > REPORT_OPTION_BUDGET_INDEX
        else options.get("current_budget", False)
    )
    repo = SqliteRepository(str(database_path))
    repo.connect()
    try:
        first, last, _, _ = _report_range(repo, date_from, date_to)
        count, net = repo._execute(
            f"SELECT COUNT(*),COALESCE(SUM(amount_minor),0) FROM statement_transaction "
            f"WHERE movement_date BETWEEN {repo.ph} AND {repo.ph}",
            (first, last),
        )[0]
        earlier = repo._execute(
            f"SELECT COUNT(*) FROM statement_transaction WHERE movement_date<{repo.ph}", (first,)
        )[0][0]
    finally:
        repo.close()
    path = create_report(
        database_path,
        template_path,
        output_path,
        date_from,
        date_to,
        unmatched_path,
        plan,
        sources,
        current_budget,
    )
    try:
        # The rolling summary runs from the first transaction, so it is comparable only with nothing earlier.
        results = check_report(path, all_transactions=not earlier, expected=(count, net / 100))
    except BseError as exc:
        results = [("Report could be checked", False, str(exc.code))]
    if any(passed is False for _, passed, _ in results):
        path = path.replace(path.with_name(f"{path.stem}-FAILED{path.suffix}"))
    return path, results


def _require_one_currency(repo) -> None:
    """Amounts are added up as they are, so a report cannot mix currencies."""
    if not repo._execute("SELECT 1 FROM sqlite_master WHERE name='statement'"):
        return
    found = repo._execute(
        "SELECT DISTINCT s.currency_code FROM statement s JOIN statement_transaction t "
        "ON t.statement_id=s.statement_id"
    )
    if len(found) > 1:
        raise BseError(
            "E-CURRENCY-MIXED",
            "statements in different currencies cannot be combined in one report",
        )


def create_report(
    database_path: str | Path, template_path: str | Path, output_path: str | Path, *args, **options
) -> Path:
    """With dates entered, the budget is the version in effect then (unless current_budget)."""
    date_from = (
        args[REPORT_OPTION_ARG_INDEX]
        if len(args) > REPORT_OPTION_ARG_INDEX
        else options.get("date_from")
    )
    date_to = (
        args[REPORT_OPTION_PAIR_INDEX]
        if len(args) > REPORT_OPTION_PAIR_INDEX
        else options.get("date_to")
    )
    unmatched_path = (
        args[REPORT_OPTION_UNMATCHED_INDEX]
        if len(args) > REPORT_OPTION_UNMATCHED_INDEX
        else options.get("unmatched_path")
    )
    plan = (
        args[REPORT_OPTION_PLAN_INDEX]
        if len(args) > REPORT_OPTION_PLAN_INDEX
        else options.get("plan")
    )
    sources = (
        args[REPORT_OPTION_SOURCES_INDEX]
        if len(args) > REPORT_OPTION_SOURCES_INDEX
        else options.get("sources")
    )
    current_budget = (
        args[REPORT_OPTION_BUDGET_INDEX]
        if len(args) > REPORT_OPTION_BUDGET_INDEX
        else options.get("current_budget", False)
    )
    repo = SqliteRepository(str(database_path))
    repo.connect()
    try:
        _require_one_currency(repo)
        dated = bool(date_from or date_to) and not current_budget
        end = _report_range(repo, date_from, date_to)[3] if dated else None
    finally:
        repo.close()
    with history.budget_as_of(Path(database_path), end, plan) as past:
        return _build_report(
            past.database if past else database_path,
            template_path,
            output_path,
            date_from,
            date_to,
            unmatched_path,
            plan,
            sources,
            past,
        )


def _build_report(database_path, template_path, output_path, *args) -> Path:
    date_from, date_to, unmatched_path, plan, sources, past = args
    template_path = Path(template_path)
    output_path = Path(output_path)
    wb = openpyxl.load_workbook(template_path)
    period_ws = mapping.find_period_sheet(wb)  # before formulas are cleared
    if "Budget Link" in wb.sheetnames:
        del wb["Budget Link"]
    for ws in wb.worksheets:
        if ws.title != "Category Expense Breakdown":
            headings.remove_added(ws)

    repo = SqliteRepository(str(database_path))
    repo.connect()
    try:
        date_from, date_to, shown_from, shown_to = _report_range(repo, date_from, date_to)
        data = summary.rolling_summary(
            repo, plan, shown_to, (lambda month: past.month(month)["budgets"]) if past else None
        )
    finally:
        repo.close()
    categories = data["budgets"]
    _write_rolling(wb["Rolling Income Expenditure"], data)
    if past:
        _write_budget_history(wb, data, past, database_path)
    # The verification reads the category tree from this tab, so it is always written.
    _write_categories(
        wb["Categories"] if "Categories" in wb.sheetnames else wb.create_sheet("Categories"),
        data["budget_tree"],
    )

    _clear_report_formulas(wb)

    repo = SqliteRepository(str(database_path))
    repo.connect()
    try:
        keep_style = _write_database_tabs(
            wb, period_ws, repo, date_from, date_to, shown_from, shown_to, unmatched_path
        )
        original = _write_original(wb, repo, date_from, date_to, sources or {})
    finally:
        repo.close()
    apply_used_range_borders(wb, skip=keep_style)
    if "Category Expense Breakdown" not in wb.sheetnames:
        breakdown = wb.create_sheet("Category Expense Breakdown")
    else:
        breakdown = wb["Category Expense Breakdown"]
    breakdown.sheet_view.showGridLines = False
    _write_breakdown(breakdown, categories)
    border_all(breakdown)
    _title_report_sheets(wb, breakdown, original, period_ws, shown_from, shown_to)
    wb.calculation.fullCalcOnLoad = True
    wb.calculation.forceFullCalc = True
    wb.calculation.calcMode = "auto"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(output_path)
    return output_path


def _clear_report_formulas(wb) -> None:
    for sheet in wb.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                if cell.data_type == "f" or (
                    isinstance(cell.value, str) and cell.value.startswith("=")
                ):
                    cell.value = None


def _title_report_sheets(wb, breakdown, original, *args) -> None:
    period_ws, shown_from, shown_to = args
    titled = [wb["Rolling Income Expenditure"], breakdown, original]
    if period_ws is not None:
        titled.append(period_ws)
    if shown_from and shown_to:
        period = period_sheet.heading_period(shown_from, shown_to)
        for ws in wb.worksheets:
            headings.write(ws, period, ws in titled)
