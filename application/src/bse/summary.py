"""The rolling summary as plain data. The spreadsheet renders it today; a UI can consume the same result."""

from __future__ import annotations

from collections import defaultdict

from . import budget, mapping
from .errors import BseError


def rolling_summary(
    repo, plan: str | None = None, date_to: str | None = None, budget_for=None
) -> dict:
    """Columns follow the major category master at the moment of the call."""
    columns = budget.major_categories(repo)
    if not columns:
        raise BseError(
            "E-BUDGET-CATEGORY", "no major categories: import a budget workbook or add one"
        )
    major_of = budget.rollup(repo)
    resolve = mapping.resolver(repo)
    nodes = budget.budget_tree(repo, plan)
    categories = [{"major": n["name"], **n} for n in nodes if not n["depth"]]
    monthly_budget = {row["major"]: row["budget"] for row in categories}
    spent = defaultdict(lambda: defaultdict(float))
    unmapped: dict[str, float] = defaultdict(float)
    for day, description, amount, source in repo._execute(
        f"SELECT movement_date,description,amount_minor,source FROM statement_transaction "
        f"WHERE movement_date<={repo.ph} ORDER BY movement_date",
        (date_to or "9999-12-31",),
    ):
        month = spent[str(day)[:7]]  # a month with income only still gets a row
        if amount >= 0:
            continue
        category = resolve(description, source)[1] or "No category"
        major = major_of(category)
        if major:
            month[major] += -amount / 100
        else:
            unmapped[" ".join(category.split())] += -amount / 100

    total = dict.fromkeys(columns, 0.0)
    allowed = dict.fromkeys(columns, 0.0)
    months = []
    for key in sorted(spent):
        values = {}
        month_budget = (
            budget_for(key) if budget_for else monthly_budget
        )  # the version in effect that month
        for column in columns:
            current = spent[key].get(column, 0.0)
            total[column] += current
            allowed[column] += month_budget.get(column, 0.0)
            values[column] = {
                "current": round(current, 2),
                "ytd": round(allowed[column] - total[column], 2),
            }
        months.append({"month": key, "values": values})
    _, rate = budget.active_plan(repo, plan)
    return {
        "columns": columns,
        "months": months,
        "totals": {
            c: {"current": round(total[c], 2), "ytd": round(allowed[c] - total[c], 2)}
            for c in columns
        },
        "unmapped": {name: round(value, 2) for name, value in sorted(unmapped.items())},
        "budgets": categories,
        "budget_tree": nodes,
        "rate": rate,
    }
