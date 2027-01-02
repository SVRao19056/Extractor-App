"""The category tree and its CRUD. Used by the CLI now and a UI later."""

from __future__ import annotations

from .errors import BseError
from .mapping import _transaction, match_key


def _clean(name) -> str:
    text = " ".join(str(name or "").split())
    if not text:
        raise BseError("E-BUDGET-CATEGORY", "a category name is required")
    return text


def _fail(message: str):
    raise BseError("E-BUDGET-CATEGORY", message)


def tree(repo) -> list[dict]:
    """Every category, parents before children, with its depth and root (major) category."""
    rows = repo._execute(
        "SELECT category_id,name,name_key,parent_id FROM category ORDER BY sort_order,category_id"
    )
    children: dict = {}
    for row in rows:
        children.setdefault(row[3], []).append(row)
    result: list[dict] = []

    def walk(parent_id, depth, root):
        for category_id, name, key, _ in children.get(parent_id, ()):
            top = root or name
            result.append(
                {
                    "id": category_id,
                    "name": name,
                    "key": key,
                    "parent_id": parent_id,
                    "depth": depth,
                    "root": top,
                }
            )
            walk(category_id, depth + 1, top)

    walk(None, 0, None)
    return result


def major_categories(repo) -> list[str]:
    return [node["name"] for node in tree(repo) if not node["depth"]]


def rollup(repo):
    """f(category) -> its root (major) category, or None when it is not in the tree."""
    table = {node["key"]: node["root"] for node in tree(repo)}
    return lambda category: table.get(match_key(category))


def _find(nodes: list[dict], name) -> dict:
    key = match_key(name)
    return next((n for n in nodes if n["key"] == key), None) or _fail(f"unknown category: {name}")


def _subtree(nodes: list[dict], node: dict) -> set:
    ids = {node["id"]}
    for other in nodes:  # parents come first
        if other["parent_id"] in ids:
            ids.add(other["id"])
    return ids


def _place(repo, category_id: int, parent_id, position: int | None) -> None:
    ph = repo.ph
    siblings = [
        n["id"] for n in tree(repo) if n["parent_id"] == parent_id and n["id"] != category_id
    ]
    siblings.insert(len(siblings) if position is None else max(position - 1, 0), category_id)
    for order, sibling in enumerate(siblings):
        repo._execute(
            f"UPDATE category SET sort_order={ph} WHERE category_id={ph}", (order, sibling)
        )


def insert(repo, name: str, parent_id=None) -> int:
    """Add a node inside the caller's transaction and return its id."""
    ph = repo.ph
    order = repo._execute("SELECT COALESCE(MAX(sort_order),-1)+1 FROM category")[0][0]
    repo._execute(
        f"INSERT INTO category (name,name_key,parent_id,sort_order) VALUES ({ph},{ph},{ph},{ph})",
        (name, match_key(name), parent_id, order),
    )
    return repo._execute(
        f"SELECT category_id FROM category WHERE name_key={ph}", (match_key(name),)
    )[0][0]


def add(repo, name, parent=None, position: int | None = None) -> None:
    name = _clean(name)

    def work():
        nodes = tree(repo)
        if any(n["key"] == match_key(name) for n in nodes):
            _fail("category already exists")
        parent_id = _find(nodes, parent)["id"] if parent else None
        _place(repo, insert(repo, name, parent_id), parent_id, position)

    _transaction(repo, work)


def move(repo, name, parent=None, *, to_top: bool = False, position: int | None = None) -> None:
    """Give a category (and its branches) another parent and/or position."""

    def work():
        nodes = tree(repo)
        node = _find(nodes, name)
        parent_id = (
            None if to_top else (_find(nodes, parent)["id"] if parent else node["parent_id"])
        )
        if parent_id in _subtree(nodes, node):
            _fail("a category cannot be placed under itself or its own branch")
        repo._execute(
            f"UPDATE category SET parent_id={repo.ph} WHERE category_id={repo.ph}",
            (parent_id, node["id"]),
        )
        _place(repo, node["id"], parent_id, position)

    _transaction(repo, work)


def _retext(repo, old: str, new: str) -> None:
    """Re-point everything that stores the old category name."""
    ph = repo.ph
    for table in ("vendor_master", "vendor_rule", "share_exclusion"):
        for (value,) in repo._execute(f"SELECT DISTINCT category FROM {table}"):
            if value is not None and match_key(value) == match_key(old):
                repo._execute(f"UPDATE {table} SET category={ph} WHERE category={ph}", (new, value))
    old_key, new_key = match_key(old), match_key(new)
    if old_key != new_key:
        for table, column in (("category_sharing", "category_key"), ("item_sharing", "major_key")):
            for row in repo._execute(f"SELECT * FROM {table} WHERE {column}={ph}", (old_key,)):
                names = (
                    ("category_key", "multiplier")
                    if table == "category_sharing"
                    else ("major_key", "item_key", "multiplier")
                )
                repo._execute(repo._ignore_insert(table, names), (new_key, *row[1:]))
            repo._execute(f"DELETE FROM {table} WHERE {column}={ph}", (old_key,))
    for category_id, major, minor, parent, frequency, shared in repo._execute(
        "SELECT category_id,major_category,minor_category,parent_major_category,payment_frequency,"
        "shared_budget_minor FROM budget_category"
    ):
        target = tuple(new if match_key(v) == match_key(old) else v for v in (major, minor))
        if target == (major, minor):
            continue
        repo._execute(
            repo._ignore_insert(
                "budget_category",
                (
                    "major_category",
                    "minor_category",
                    "parent_major_category",
                    "payment_frequency",
                    "shared_budget_minor",
                ),
            ),
            (*target, parent, frequency, shared),
        )
        repo._execute(
            f"UPDATE budget_item SET major_category={ph},minor_category={ph} "
            f"WHERE major_category={ph} AND minor_category={ph}",
            (*target, major, minor),
        )
        repo._execute(f"DELETE FROM budget_category WHERE category_id={ph}", (category_id,))


def rename(repo, old, new) -> None:
    new = _clean(new)

    def work():
        nodes = tree(repo)
        node = _find(nodes, old)
        if match_key(new) != node["key"] and any(n["key"] == match_key(new) for n in nodes):
            _fail("a category with that name already exists")
        ph = repo.ph
        repo._execute(
            f"UPDATE category SET name={ph},name_key={ph} WHERE category_id={ph}",
            (new, match_key(new), node["id"]),
        )
        if new != node["name"]:
            _retext(repo, node["name"], new)

    _transaction(repo, work)


def delete(repo, name, move_to=None) -> None:
    """Refused while it has branches or items, unless they are moved to another category."""

    def work():
        ph = repo.ph
        nodes = tree(repo)
        node = _find(nodes, name)
        children = [n for n in nodes if n["parent_id"] == node["id"]]
        used = any(
            node["key"] in (match_key(a), match_key(b))
            for a, b in repo._execute("SELECT major_category,minor_category FROM budget_item")
        )
        if children or used:
            if move_to is None:
                _fail("category is in use: give a category to move its contents to")
            target = _find(nodes, move_to)
            if target["id"] in _subtree(nodes, node):
                _fail("cannot move contents into the branch being deleted")
            for child in children:
                repo._execute(
                    f"UPDATE category SET parent_id={ph} WHERE category_id={ph}",
                    (target["id"], child["id"]),
                )
            _retext(repo, node["name"], target["name"])
        repo._execute(f"DELETE FROM category WHERE category_id={ph}", (node["id"],))
        repo._execute(f"DELETE FROM category_sharing WHERE category_key={ph}", (node["key"],))

    _transaction(repo, work)
