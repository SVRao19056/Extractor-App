"""Create, change and delete budget values from a 'Budget Updates' spreadsheet. All rows apply, or none."""

from __future__ import annotations

from pathlib import Path

import openpyxl
from openpyxl.styles import Font

from . import budget
from .errors import BseError
from .mapping import _open, _transaction, match_key, set_text
from .persistence.base import validate_sql_identifier, validate_sql_identifiers

SHEET = "Budget Updates"
HEADERS = (
    "Action",
    "Type",
    "Plan",
    "Description",
    "Major Category",
    "Minor Category",
    "Payment Frequency",
    "Amount",
)
ACTIONS, TYPES = ("add", "change", "delete"), ("item", "income")
MAX_ROWS = 1000
MAX_AMOUNT_MINOR = (
    1_000_000_000  # Limits workbook amounts to the supported ten-decimal-digit range.
)


def _text(value) -> str:
    return " ".join(str(value if value is not None else "").split())


class _Rows:
    """Validates and applies one row at a time inside the caller's transaction."""

    def __init__(self, repo, currency: str):
        self.repo, self.currency, self.ph = repo, currency, repo.ph
        self.major_of = budget.rollup(repo)
        self.majors = {match_key(m): m for m in budget.major_categories(repo)}
        self.minors = {n["key"]: n["name"] for n in budget.tree(repo)}
        self.frequencies = {
            match_key(r[0]): r[0] for r in repo._execute("SELECT name FROM payment_frequency")
        }
        self.plans = {match_key(r[0]): r[0] for r in repo._execute("SELECT plan FROM budget_plan")}

    def find(self, table: str, key_column: str, where: dict) -> list:
        safe_table = validate_sql_identifier(table)
        safe_key = validate_sql_identifier(key_column)
        safe_where = validate_sql_identifiers(where.keys())
        rows = self.repo._execute(f"SELECT {safe_key},{','.join(safe_where)} FROM {safe_table}")
        wanted = [match_key(v) for v in where.values()]
        return [r[0] for r in rows if [match_key(v) for v in r[1:]] == wanted]

    def amount(self, value, required: bool) -> int | None:
        if value in (None, ""):
            if required:
                raise ValueError("Amount is required")
            return None
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not 0 <= value <= MAX_AMOUNT_MINOR
        ):
            raise ValueError("Amount must be a number of zero or more")
        return round(value * 100)

    def income(self, action, description, extra, amount) -> None:
        if any(extra):
            raise ValueError("income rows use only Description and Amount")
        found = self.find(
            "budget_income",
            "budget_income_id",
            {"description": description, "currency_code": self.currency},
        )
        minor = self.amount(amount, action != "delete")
        if action == "add":
            if found:
                raise ValueError("this income already exists; use change")
            self.repo._execute(
                "INSERT INTO budget_income (description,amount_minor,currency_code) "
                f"VALUES ({self.ph},{self.ph},{self.ph})",
                (description, minor, self.currency),
            )
            return
        if len(found) != 1:
            raise ValueError("no income with that description")
        if action == "delete":
            self.repo._execute(
                f"DELETE FROM budget_income WHERE budget_income_id={self.ph}", (found[0],)
            )
        else:
            self.repo._execute(
                f"UPDATE budget_income SET amount_minor={self.ph} WHERE budget_income_id={self.ph}",
                (minor, found[0]),
            )

    def item(self, action, plan, description, *details) -> None:
        major, minor, frequency, amount = details
        plan = self._resolve_plan(plan)
        major, minor = self._resolve_categories(major, minor)
        frequency = self._resolve_frequency(frequency)
        found = self.find(
            "budget_item",
            "budget_item_id",
            {
                "plan": plan,
                "description": description,
                "major_category": major,
                "minor_category": minor,
            },
        )
        value = self.amount(amount, action == "add")
        if action == "add":
            if found:
                raise ValueError("this item already exists; use change")
            if not frequency:
                raise ValueError("Payment Frequency is required")
            self.repo._execute(
                self.repo._ignore_insert("budget_category", ("major_category", "minor_category")),
                (major, minor),
            )
            budget._add_masters(self.repo, description, major, minor)
            self.repo._execute(
                "INSERT INTO budget_item (plan,description,major_category,minor_category,payment_frequency,"
                f"amount_per_frequency_minor,currency_code) VALUES ({','.join([self.ph] * 7)})",
                (plan, description, major, minor, frequency, value, self.currency),
            )
            return
        if len(found) != 1:
            raise ValueError("no item with that plan, description and categories")
        if action == "delete":
            self.repo._execute(
                f"DELETE FROM budget_item WHERE budget_item_id={self.ph}", (found[0],)
            )
            return
        if value is None and not frequency:
            raise ValueError("give a new Amount, Payment Frequency or both")
        self._update_item(found[0], value, frequency)

    def _resolve_plan(self, plan):
        if not plan:
            return budget.active_plan(self.repo)[0]
        resolved = self.plans.get(match_key(plan))
        if resolved is None:
            raise ValueError("unknown plan")
        return resolved

    def _resolve_categories(self, major, minor):
        if match_key(major) not in self.majors:
            raise ValueError("unknown major category")
        major = self.majors[match_key(major)]
        if match_key(minor) not in self.minors or self.major_of(minor) != major:
            raise ValueError("the minor category is not under that major category")
        return major, self.minors[match_key(minor)]

    def _resolve_frequency(self, frequency):
        if not frequency:
            return None
        resolved = self.frequencies.get(match_key(frequency))
        if resolved is None:
            raise ValueError("unknown payment frequency")
        return resolved

    def _update_item(self, item_id, amount, frequency):
        for column, new in (
            ("amount_per_frequency_minor", amount),
            ("payment_frequency", frequency or None),
        ):
            if new is not None:
                safe_col = validate_sql_identifier(column)
                self.repo._execute(
                    f"UPDATE budget_item SET {safe_col}={self.ph} WHERE budget_item_id={self.ph}",
                    (new, item_id),
                )


def apply_workbook(repo, path, currency: str) -> dict:
    """Apply every row with an Action. Raises E-BUDGET-UPDATE naming the bad rows, changing nothing."""
    wb = _open(path)
    if SHEET not in wb.sheetnames:
        raise BseError("E-BUDGET-UPDATE", f"no tab named '{SHEET}'")
    rows = list(wb[SHEET].iter_rows(max_col=len(HEADERS), values_only=True))
    if not rows or tuple(_text(v) for v in rows[0]) != HEADERS:
        raise BseError("E-BUDGET-UPDATE", "unexpected column headings")
    wanted = [(number, row) for number, row in enumerate(rows[1:], start=2) if _text(row[0])]
    if not wanted:
        raise BseError("E-BUDGET-UPDATE", "no row has an Action")
    if len(wanted) > MAX_ROWS:
        raise BseError("E-BUDGET-UPDATE", f"more than {MAX_ROWS} changes")

    def work():
        handler, errors, counts = _Rows(repo, currency), [], dict.fromkeys(ACTIONS, 0)
        for number, row in wanted:
            action, kind, plan, description, major, minor, frequency = (_text(v) for v in row[:7])
            action, kind = action.casefold(), kind.casefold()
            try:
                if action not in ACTIONS or kind not in TYPES:
                    raise ValueError("Action must be add, change or delete; Type item or income")
                if not description:
                    raise ValueError("Description is required")
                if kind == "income":
                    handler.income(action, description, (plan, major, minor, frequency), row[7])
                else:
                    handler.item(action, plan, description, major, minor, frequency, row[7])
                counts[action] += 1
            except ValueError as problem:
                errors.append(f"row {number}: {problem}")
        if errors:
            raise BseError("E-BUDGET-UPDATE", "; ".join(errors[:20]))
        return counts

    return _transaction(repo, work)


def write_template(repo, path) -> Path:
    """A blank update sheet listing the current items and income, ready for an Action."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = SHEET
    ws.append(HEADERS)
    plan = budget.active_plan(repo)[0]
    rows = [
        (None, "item", r[0], r[1], r[2], r[3], r[4], r[5] / 100)
        for r in repo._execute(
            "SELECT plan,description,major_category,minor_category,payment_frequency,amount_per_frequency_minor "
            f"FROM budget_item WHERE plan IN ('',{repo.ph}) ORDER BY budget_item_id",
            (plan,),
        )
    ]
    rows += [
        (None, "income", None, r[0], None, None, None, r[1] / 100)
        for r in repo._execute(
            "SELECT description,amount_minor FROM budget_income ORDER BY budget_income_id"
        )
    ]
    for number, row in enumerate(rows, start=2):
        for column, value in enumerate(row, start=1):
            set_text(ws.cell(number, column), value)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for letter, width in zip("ABCDEFGH", (10, 10, 18, 36, 24, 26, 20, 12), strict=False):
        ws.column_dimensions[letter].width = width
    path = Path(path)
    if path.exists():
        raise BseError("E-BUDGET-UPDATE", "that file already exists")
    wb.save(path)
    path.chmod(0o600)
    return path
