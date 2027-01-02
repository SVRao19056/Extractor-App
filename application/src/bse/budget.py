"""Budget model. Masters and items come from an imported workbook; all totals are computed.

The importer finds tables by their column headings, never by tab names or cell addresses.
"""

from __future__ import annotations

import math

from .categories import insert, major_categories, tree
from .errors import BseError
from .mapping import _open, _transaction, match_key

CATEGORY_HEADINGS = ("major category", "minor category", "parent major category")
ITEM_HEADINGS = (
    "item description",
    "major category",
    "minor category",
    "payment frequency",
    "amt per freq (€)",
)
SUPPLEMENT_HEADINGS = ("name", "tablet count", "total cost (€)", "daily dosage")
SHARED_HEADING = "shared budget"
RATE_HEADING = "mean eur/usd rate"


def _name(value) -> str:
    return " ".join(str(value or "").split())


def active_plan(repo, plan: str | None = None) -> tuple[str, float | None]:
    """(plan name, USD per EUR). The first imported plan unless one is named."""
    rows = repo._execute("SELECT plan,usd_per_eur FROM budget_plan ORDER BY sort_order")
    if plan is None:
        return tuple(rows[0]) if rows else ("", None)
    for name, rate in rows:
        if match_key(name) == match_key(plan):
            return name, rate
    raise BseError("E-BUDGET-CATEGORY", "unknown budget plan")


def _lines(repo, plan: str | None) -> list[tuple]:
    """(category, description, monthly euros, major key) for the plan and hand-added items."""
    ph = repo.ph
    name, _ = active_plan(repo, plan)
    known = {node["key"]: node["name"] for node in tree(repo)}
    return [
        (
            known.get(match_key(minor)) or known.get(match_key(major)) or major,
            description,
            amount * periods / 12 / 100,
            match_key(major),
        )
        for major, minor, description, amount, periods in repo._execute(
            "SELECT i.major_category,i.minor_category,i.description,i.amount_per_frequency_minor,"
            "f.periods_per_year FROM budget_item i JOIN payment_frequency f ON f.name=i.payment_frequency "
            f"WHERE i.active=1 AND i.plan IN ('',{ph}) ORDER BY i.budget_item_id",
            (name,),
        )
    ]


def items(repo, plan: str | None = None) -> list[tuple[str, str, float]]:
    return [line[:3] for line in _lines(repo, plan)]


def _multipliers(repo, nodes: list[dict]):
    """f(category, major key, description) -> the item's own setting, else the nearest category default."""
    defaults = dict(repo._execute("SELECT category_key,multiplier FROM category_sharing"))
    own = {
        (major, item): value
        for major, item, value in repo._execute(
            "SELECT major_key,item_key,multiplier FROM item_sharing"
        )
        if value is not None
    }
    by_id = {node["id"]: node for node in nodes}
    by_key = {node["key"]: node for node in nodes}

    def multiplier(category, major_key, description):
        if (major_key, match_key(description)) in own:
            return own[(major_key, match_key(description))]
        node = by_key.get(match_key(category))
        while node:
            if node["key"] in defaults:
                return defaults[node["key"]]
            node = by_id.get(node["parent_id"])
        return 1

    return multiplier


def budget_tree(repo, plan: str | None = None) -> list[dict]:
    """Every category with amounts totalled from its own items and all its branches.

    'shared' sums each item times its multiplier (None when nothing is shared); it is never stored.
    'budget' is the shared value when there is one, otherwise the monthly total.
    """
    _, rate = active_plan(repo, plan)
    nodes = tree(repo)
    by_id = {node["id"]: node for node in nodes}
    by_key = {node["key"]: node for node in nodes}
    for node in nodes:
        node.update(
            monthly=0.0,
            weighted=0.0,
            has_shared=False,
            dollars=0 if rate else None,
            budget_dollars=0 if rate else None,
        )
    multiplier = _multipliers(repo, nodes)
    for category, description, monthly, major_key in _lines(repo, plan):
        factor = multiplier(category, major_key, description)
        node = by_key.get(match_key(category))
        while node:
            node["monthly"] += monthly
            node["weighted"] += monthly * factor
            node["has_shared"] = node["has_shared"] or factor > 1
            if rate:
                node["dollars"] += dollars(monthly, rate)
                node["budget_dollars"] += dollars(monthly * factor, rate)
            node = by_id.get(node["parent_id"])
    for node in nodes:
        node["shared"] = round(node["weighted"], 2) if node["has_shared"] else None
        node["budget"] = node["shared"] or node["monthly"]
    return nodes


def category_budgets(repo, plan: str | None = None) -> list[dict]:
    """The major (root) categories only."""
    return [
        {"major": n["name"], **{k: n[k] for k in ("monthly", "shared", "budget", "dollars")}}
        for n in budget_tree(repo, plan)
        if not n["depth"]
    ]


def dollars(euros: float, rate: float) -> int:
    """Dollars needed for a monthly item, rounded up to a whole dollar."""
    return math.ceil(round(euros * rate, 6))


def _add_masters(repo, description, major, minor) -> None:
    """Make sure the item's categories are in the tree (minor under major)."""
    known = {node["key"]: node["id"] for node in tree(repo)}
    parent = known.get(match_key(major)) or insert(repo, major)
    if match_key(minor) not in known and match_key(minor) != match_key(major):
        insert(repo, minor, parent)
    repo._execute(repo._ignore_insert("minor_category", ("name",)), (minor,))
    repo._execute(repo._ignore_insert("budget_item_master", ("description",)), (description,))


def _find(rows, headings):
    """(row index, column index) of the first run of these headings."""
    for r, row in enumerate(rows):
        keys = [match_key(v) for v in row]
        for c in range(len(keys) - len(headings) + 1):
            if tuple(keys[c : c + len(headings)]) == headings:
                return r, c
    return None


def _number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _read_items(rows, r, c, ws):
    plan = {"name": ws.title, "items": [], "rate": None, "supplements": [], "shared": {}}
    for number, row in enumerate(rows[r + 1 :], start=r + 2):
        description, major, minor, frequency, amount = row[c : c + 5]
        if not _name(major):
            break
        if _number(amount) is None or amount < 0 or not _name(description) or not _name(minor):
            raise BseError("E-BUDGET-AMOUNT", f"invalid budget item on row {number}")
        plan["items"].append(
            (_name(description), _name(major), _name(minor), _name(frequency), amount)
        )
    return plan


def _read_plan_extras(rows, plan):
    for r2, row in enumerate(rows[:-1]):
        for c2, value in enumerate(row):
            if RATE_HEADING in match_key(value):
                plan["rate"] = _number(rows[r2 + 1][c2])
    found = _find(rows, SUPPLEMENT_HEADINGS)
    if found:
        for row in rows[found[0] + 1 :]:
            values = row[found[1] : found[1] + 4]
            if not all(_number(v) is not None for v in values[1:]) or not _name(values[0]):
                break
            plan["supplements"].append((_name(values[0]), *values[1:]))
    for r2, row in enumerate(rows):
        keys = [match_key(v) for v in row]
        if SHARED_HEADING in keys and keys[0] == "major category":
            column = keys.index(SHARED_HEADING)
            for data in rows[r2 + 1 :]:
                if not _name(data[0]):
                    break
                if _number(data[column]) and _number(data[1]):
                    plan["shared"][match_key(data[0])] = data[column] / data[1]
            break


def _read(wb):
    categories, plans = None, []
    for ws in wb.worksheets:
        rows = [tuple(r) for r in ws.iter_rows(values_only=True)]
        found = _find(rows, CATEGORY_HEADINGS)
        if found:
            categories = [
                (row[found[1] : found[1] + 4] + (None,) * 4)[:4] for row in rows[found[0] + 1 :]
            ]
            continue
        found = _find(rows, ITEM_HEADINGS)
        if not found:
            continue
        r, c = found
        plan = _read_items(rows, r, c, ws)
        _read_plan_extras(rows, plan)
        plans.append(plan)
    if not categories or not any(p["items"] for p in plans):
        raise BseError("E-FILE-FORMAT", "no category table or no budget item table found")
    return categories, plans


def import_workbook(repo, path, currency: str, replace: bool = False) -> dict:
    """Replace the category masters and budget plans from a budget workbook."""
    if not replace and major_categories(repo):
        raise BseError(
            "E-BUDGET-CATEGORY",
            "categories already exist: importing would discard edits (use --replace)",
        )
    categories, plans = _read(_open(path))
    ph = repo.ph
    majors = list(dict.fromkeys(_name(r[0]) for r in categories if _name(r[0])))
    by_key = {match_key(m): m for m in majors}
    frequencies = {
        match_key(r[0]): r[0] for r in repo._execute("SELECT name FROM payment_frequency")
    }
    for plan in plans:
        for description, major, _, frequency, _ in plan["items"]:
            if match_key(major) not in by_key or match_key(frequency) not in frequencies:
                raise BseError(
                    "E-BUDGET-CATEGORY", f"unknown category or frequency for item: {description}"
                )

    def insert_categories():
        ids = {}
        for major in majors:
            ids[match_key(major)] = insert(repo, major)
        edges = {}
        for _, child, parent, _ in categories:
            if _name(child) and _name(parent) and match_key(child) != match_key(parent):
                edges.setdefault(match_key(child), (_name(child), match_key(parent)))
        while True:
            ready = [(k, v) for k, v in edges.items() if k not in ids and v[1] in ids]
            if not ready:
                break
            for key, (name, parent_key) in ready:
                ids[key] = insert(repo, name, ids[parent_key])
        orphans = [name for key, (name, _) in edges.items() if key not in ids]
        if orphans:
            raise BseError(
                "E-BUDGET-CATEGORY", f"parent category not found for: {', '.join(orphans)}"
            )

    def insert_plans():
        for order, plan in enumerate(plans):
            repo._execute(
                f"INSERT INTO budget_plan (plan,sort_order,usd_per_eur) VALUES ({ph},{ph},{ph})",
                (plan["name"], order, plan["rate"]),
            )
            for description, major, minor, frequency, amount in plan["items"]:
                resolved_major = by_key[match_key(major)]
                repo._execute(
                    repo._ignore_insert("budget_category", ("major_category", "minor_category")),
                    (resolved_major, minor),
                )
                _add_masters(repo, description, major, minor)
                repo._execute(
                    "INSERT INTO budget_item (plan,description,major_category,minor_category,payment_frequency,"
                    f"amount_per_frequency_minor,currency_code) VALUES ({ph},{ph},{ph},{ph},{ph},{ph},{ph})",
                    (
                        plan["name"],
                        description,
                        major,
                        minor,
                        frequencies[match_key(frequency)],
                        round(amount * 100),
                        currency,
                    ),
                )
            for number, row in enumerate(plan["supplements"]):
                repo._execute(
                    "INSERT INTO supplement_item (plan,line_no,name,tablet_count,total_cost,daily_dosage) "
                    f"VALUES ({ph},{ph},{ph},{ph},{ph},{ph})",
                    (plan["name"], number, *row),
                )

    def work():
        for table in ("budget_item", "budget_plan", "supplement_item"):
            repo._execute(f"DELETE FROM {table}")
        repo._execute("UPDATE category SET parent_id=NULL")
        repo._execute("DELETE FROM category")
        insert_categories()
        insert_plans()
        # Sharing settings are the user's: add what is new and never overwrite.
        for key, multiplier in plans[0]["shared"].items():
            repo._execute(
                repo._ignore_insert("category_sharing", ("category_key", "multiplier")),
                (key, multiplier),
            )
        for plan in plans:
            for description, major, *_ in plan["items"]:
                repo._execute(
                    repo._ignore_insert("item_sharing", ("major_key", "item_key")),
                    (match_key(major), match_key(description)),
                )

    _transaction(repo, work)
    for item in orphaned_sharing(repo):
        print(f"sharing setting has no matching budget item: {item}")
    return {
        "major": len(majors),
        "plans": len(plans),
        "items": sum(len(p["items"]) for p in plans),
        "supplements": sum(len(p["supplements"]) for p in plans),
    }


def orphaned_sharing(repo) -> list[str]:
    """Item settings whose item is no longer in the budget (for example after a rename)."""
    current = {
        (match_key(a), match_key(b))
        for a, b in repo._execute("SELECT major_category,description FROM budget_item")
    }
    return [
        f"{major} / {item}"
        for major, item in repo._execute(
            "SELECT major_key,item_key FROM item_sharing WHERE multiplier IS NOT NULL"
        )
        if (major, item) not in current
    ]


def share_item(repo, major, description, multiplier: float | None) -> None:
    """Set one item's multiplier; None makes it follow its category again."""
    if multiplier is not None and multiplier < 1:
        raise BseError("E-BUDGET-AMOUNT", "multiplier must be 1 or more")
    key = (match_key(major), match_key(description))
    if not any(
        (match_key(a), match_key(b)) == key
        for a, b in repo._execute("SELECT major_category,description FROM budget_item")
    ):
        raise BseError(
            "E-BUDGET-CATEGORY", "no budget item with that major category and description"
        )
    repo._execute(repo._ignore_insert("item_sharing", ("major_key", "item_key")), key)
    repo._execute(
        f"UPDATE item_sharing SET multiplier={repo.ph} WHERE major_key={repo.ph} AND item_key={repo.ph}",
        (multiplier, *key),
    )


def share_category(repo, name, multiplier: float | None) -> None:
    """Set or (None) remove a category's default multiplier."""
    if multiplier is not None and multiplier < 1:
        raise BseError("E-BUDGET-AMOUNT", "multiplier must be 1 or more")
    if match_key(name) not in {node["key"] for node in tree(repo)}:
        raise BseError("E-BUDGET-CATEGORY", "unknown category")
    repo._execute(f"DELETE FROM category_sharing WHERE category_key={repo.ph}", (match_key(name),))
    if multiplier is not None:
        repo._execute(
            f"INSERT INTO category_sharing (category_key,multiplier) VALUES ({repo.ph},{repo.ph})",
            (match_key(name), multiplier),
        )


def sharing_rows(repo, plan: str | None = None) -> list[tuple[str, str, float, float]]:
    """(category, item, monthly euros, effective multiplier)."""
    multiplier = _multipliers(repo, tree(repo))
    return [
        (category, description, monthly, multiplier(category, major, description))
        for category, description, monthly, major in _lines(repo, plan)
    ]


def rollup(repo):
    """Map any category or subcategory name to its root major category name."""
    nodes = tree(repo)
    by_id = {node["id"]: node for node in nodes}
    by_key = {node["key"]: node for node in nodes}

    def major_of(category: str | None) -> str | None:
        node = by_key.get(match_key(category or ""))
        while node and node.get("parent_id"):
            parent = by_id.get(node["parent_id"])
            if not parent:
                break
            node = parent
        return node["name"] if node else None

    return major_of
