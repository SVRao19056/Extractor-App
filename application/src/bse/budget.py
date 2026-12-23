"""Budget model. Masters and items come from an imported workbook; all totals are computed.

The importer finds tables by their column headings, never by tab names or cell addresses.
"""
from __future__ import annotations

import math

from .errors import BseError
from .mapping import _open, _transaction, match_key

CATEGORY_HEADINGS = ("major category", "minor category", "parent major category")
ITEM_HEADINGS = ("item description", "major category", "minor category", "payment frequency", "amt per freq (€)")
SUPPLEMENT_HEADINGS = ("name", "tablet count", "total cost (€)", "daily dosage")
SHARED_HEADING = "shared budget"
RATE_HEADING = "mean eur/usd rate"


def _name(value) -> str:
    return " ".join(str(value or "").split())


def major_categories(repo) -> list[str]:
    """The major category master, in its imported order."""
    return [r[0] for r in repo._execute(
        "SELECT name FROM major_category ORDER BY CASE WHEN sort_order IS NULL THEN 1 ELSE 0 END,sort_order,name")]


def rollup(repo):
    """f(category) -> major category, or None. A major maps to itself, a minor to its parent."""
    table = {match_key(name): name for name in major_categories(repo)}
    for key, major in repo._execute("SELECT minor_key,major_name FROM category_map"):
        table.setdefault(key, major)
    return lambda category: table.get(match_key(category))


def active_plan(repo, plan: str | None = None) -> tuple[str, float | None]:
    """(plan name, USD per EUR). The first imported plan unless one is named."""
    rows = repo._execute("SELECT plan,usd_per_eur FROM budget_plan ORDER BY sort_order")
    if plan is None:
        return tuple(rows[0]) if rows else ("", None)
    for name, rate in rows:
        if match_key(name) == match_key(plan):
            return name, rate
    raise BseError("E-BUDGET-CATEGORY", "unknown budget plan")


def items(repo, plan: str | None = None) -> list[tuple[str, str, float]]:
    """(major category, description, monthly euros) for the plan and for items added by hand."""
    ph = repo.ph
    name, _ = active_plan(repo, plan)
    return [(major, description, amount * periods / 12 / 100) for major, description, amount, periods in
            repo._execute(
                "SELECT i.major_category,i.description,i.amount_per_frequency_minor,f.periods_per_year "
                "FROM budget_item i JOIN payment_frequency f ON f.name=i.payment_frequency "
                f"WHERE i.active=1 AND i.plan IN ('',{ph}) ORDER BY i.budget_item_id", (name,))]


def category_budgets(repo, plan: str | None = None) -> list[dict]:
    """Per major category: monthly total, dollars, shared value and the budget that applies."""
    _, rate = active_plan(repo, plan)
    lines = items(repo, plan)
    result = []
    for major, multiplier in [(m, repo._execute(
            f"SELECT shared_multiplier FROM major_category WHERE name={repo.ph}", (m,))[0][0])
            for m in major_categories(repo)]:
        own = [monthly for item_major, _, monthly in lines if match_key(item_major) == match_key(major)]
        monthly = sum(own)
        fixed = sum(value for name, value in repo._execute(
            "SELECT major_category,shared_budget_minor FROM budget_category")
            if value and match_key(name) == match_key(major)) / 100
        shared = fixed or (round(monthly * multiplier, 2) if multiplier else None)
        result.append({"major": major, "monthly": monthly, "shared": shared, "budget": shared or monthly,
                       "dollars": sum(dollars(m, rate) for m in own) if rate else None})
    return result


def dollars(euros: float, rate: float) -> int:
    """Dollars needed for a monthly item, rounded up to a whole dollar."""
    return math.ceil(round(euros * rate, 6))


def _add_masters(repo, description, major, minor) -> None:
    repo._execute(repo._ignore_insert("major_category", ("name",)), (major,))
    repo._execute(repo._ignore_insert("minor_category", ("name",)), (minor,))
    repo._execute(repo._ignore_insert("budget_item_master", ("description",)), (description,))


def _find(rows, headings):
    """(row index, column index) of the first run of these headings."""
    for r, row in enumerate(rows):
        keys = [match_key(v) for v in row]
        for c in range(len(keys) - len(headings) + 1):
            if tuple(keys[c:c + len(headings)]) == headings:
                return r, c
    return None


def _number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _read(wb):
    categories, plans = None, []
    for ws in wb.worksheets:
        rows = [tuple(r) for r in ws.iter_rows(values_only=True)]
        found = _find(rows, CATEGORY_HEADINGS)
        if found:
            categories = [(row[found[1]:found[1] + 4] + (None,) * 4)[:4] for row in rows[found[0] + 1:]]
            continue
        found = _find(rows, ITEM_HEADINGS)
        if not found:
            continue
        r, c = found
        plan = {"name": ws.title, "items": [], "rate": None, "supplements": [], "shared": {}}
        for number, row in enumerate(rows[r + 1:], start=r + 2):
            description, major, minor, frequency, amount = row[c:c + 5]
            if not _name(major):
                break
            if _number(amount) is None or amount < 0 or not _name(description) or not _name(minor):
                raise BseError("E-BUDGET-AMOUNT", f"invalid budget item on row {number}")
            plan["items"].append((_name(description), _name(major), _name(minor), _name(frequency), amount))
        for r2, row in enumerate(rows[:-1]):
            for c2, value in enumerate(row):
                if RATE_HEADING in match_key(value):
                    plan["rate"] = _number(rows[r2 + 1][c2])
        found = _find(rows, SUPPLEMENT_HEADINGS)
        if found:
            for row in rows[found[0] + 1:]:
                values = row[found[1]:found[1] + 4]
                if not all(_number(v) is not None for v in values[1:]) or not _name(values[0]):
                    break
                plan["supplements"].append((_name(values[0]), *values[1:]))
        for r2, row in enumerate(rows):
            keys = [match_key(v) for v in row]
            if SHARED_HEADING in keys and keys[0] == "major category":
                column = keys.index(SHARED_HEADING)
                for data in rows[r2 + 1:]:
                    if not _name(data[0]):
                        break
                    if _number(data[column]) and _number(data[1]):
                        plan["shared"][match_key(data[0])] = data[column] / data[1]
                break
        plans.append(plan)
    if not categories or not any(p["items"] for p in plans):
        raise BseError("E-FILE-FORMAT", "no category table or no budget item table found")
    return categories, plans


def import_workbook(repo, path, currency: str, replace: bool = False) -> dict:
    """Replace the category masters and budget plans from a budget workbook."""
    if not replace and major_categories(repo):
        raise BseError("E-BUDGET-CATEGORY", "categories already exist: importing would discard edits (use --replace)")
    categories, plans = _read(_open(path))
    ph = repo.ph
    majors = list(dict.fromkeys(_name(r[0]) for r in categories if _name(r[0])))
    by_key = {match_key(m): m for m in majors}
    frequencies = {match_key(r[0]): r[0] for r in repo._execute("SELECT name FROM payment_frequency")}
    for plan in plans:
        for description, major, _, frequency, _ in plan["items"]:
            if match_key(major) not in by_key or match_key(frequency) not in frequencies:
                raise BseError("E-BUDGET-CATEGORY", f"unknown category or frequency for item: {description}")

    def work():
        for table in ("budget_item", "budget_plan", "supplement_item", "category_map", "major_category"):
            repo._execute(f"DELETE FROM {table}")
        shared = plans[0]["shared"]
        for order, major in enumerate(majors):
            repo._execute(f"INSERT INTO major_category (name,sort_order,shared_multiplier) VALUES ({ph},{ph},{ph})",
                          (major, order, shared.get(match_key(major))))
        relations = {}
        for _, minor, parent, frequency in categories:
            if _name(minor) and match_key(parent) in by_key:
                relations.setdefault(match_key(minor), (_name(minor), by_key[match_key(parent)], _name(frequency)))
        for key, row in relations.items():
            repo._execute("INSERT INTO category_map (minor_key,minor_name,major_name,payment_frequency) "
                          f"VALUES ({ph},{ph},{ph},{ph})", (key, *row))
        for order, plan in enumerate(plans):
            repo._execute(f"INSERT INTO budget_plan (plan,sort_order,usd_per_eur) VALUES ({ph},{ph},{ph})",
                          (plan["name"], order, plan["rate"]))
            for description, major, minor, frequency, amount in plan["items"]:
                major = by_key[match_key(major)]
                repo._execute(repo._ignore_insert("budget_category", ("major_category", "minor_category")),
                              (major, minor))
                _add_masters(repo, description, major, minor)
                repo._execute(
                    "INSERT INTO budget_item (plan,description,major_category,minor_category,payment_frequency,"
                    f"amount_per_frequency_minor,currency_code) VALUES ({ph},{ph},{ph},{ph},{ph},{ph},{ph})",
                    (plan["name"], description, major, minor, frequencies[match_key(frequency)],
                     round(amount * 100), currency))
            for number, row in enumerate(plan["supplements"]):
                repo._execute(
                    "INSERT INTO supplement_item (plan,line_no,name,tablet_count,total_cost,daily_dosage) "
                    f"VALUES ({ph},{ph},{ph},{ph},{ph},{ph})", (plan["name"], number, *row))
    _transaction(repo, work)
    return {"major": len(majors), "plans": len(plans), "items": sum(len(p["items"]) for p in plans),
            "supplements": sum(len(p["supplements"]) for p in plans)}
