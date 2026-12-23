"""Create, read, update and delete major and minor categories. Used by the CLI now and a UI later."""
from __future__ import annotations

from . import budget
from .errors import BseError
from .mapping import _transaction, match_key


def _clean(name) -> str:
    text = " ".join(str(name or "").split())
    if not text:
        raise BseError("E-BUDGET-CATEGORY", "a category name is required")
    return text


def _fail(message: str):
    raise BseError("E-BUDGET-CATEGORY", message)


def _major(repo, name) -> str:
    found = next((m for m in budget.major_categories(repo) if match_key(m) == match_key(name)), None)
    return found if found is not None else _fail(f"unknown major category: {name}")


def _minor(repo, name) -> tuple:
    rows = repo._execute(f"SELECT minor_key,minor_name,major_name FROM category_map WHERE minor_key={repo.ph}",
                         (match_key(name),))
    return rows[0] if rows else _fail(f"unknown minor category: {name}")


def list_categories(repo) -> list[dict]:
    minors: dict[str, list[str]] = {}
    for minor, major in repo._execute("SELECT minor_name,major_name FROM category_map ORDER BY minor_key"):
        minors.setdefault(match_key(major), []).append(minor)
    return [{"major": m, "minors": minors.get(match_key(m), [])} for m in budget.major_categories(repo)]


def _write_order(repo, names: list[str]) -> None:
    for order, name in enumerate(names):
        repo._execute(f"UPDATE major_category SET sort_order={repo.ph} WHERE name={repo.ph}", (order, name))


def add_major(repo, name, position: int | None = None) -> None:
    name = _clean(name)

    def work():
        names = budget.major_categories(repo)
        if match_key(name) in map(match_key, names):
            _fail("major category already exists")
        repo._execute(f"INSERT INTO major_category (name) VALUES ({repo.ph})", (name,))
        names.insert(len(names) if position is None else max(position - 1, 0), name)
        _write_order(repo, names)
    _transaction(repo, work)


def move_major(repo, name, position: int) -> None:
    def work():
        current = _major(repo, name)
        names = [m for m in budget.major_categories(repo) if m != current]
        names.insert(max(position - 1, 0), current)
        _write_order(repo, names)
    _transaction(repo, work)


def _replace_value(repo, table: str, old: str, new: str) -> None:
    """Re-point stored category text (vendor master, rules) that names the old category."""
    ph = repo.ph
    for (value,) in repo._execute(f"SELECT DISTINCT category FROM {table}"):
        if value is not None and match_key(value) == match_key(old):
            repo._execute(f"UPDATE {table} SET category={ph} WHERE category={ph}", (new, value))


def _repoint_pairs(repo, column: str, old: str, new: str) -> None:
    """Move budget items from pairs naming 'old' (as major or minor) to the same pair under 'new'."""
    ph = repo.ph
    for category_id, major, minor, parent, frequency, shared in repo._execute(
            "SELECT category_id,major_category,minor_category,parent_major_category,payment_frequency,"
            "shared_budget_minor FROM budget_category"):
        if match_key(major if column == "major_category" else minor) != match_key(old):
            continue
        target = (new, minor) if column == "major_category" else (major, new)
        repo._execute(repo._ignore_insert(
            "budget_category", ("major_category", "minor_category", "parent_major_category",
                                "payment_frequency", "shared_budget_minor")),
            (*target, parent, frequency, shared))
        repo._execute(f"UPDATE budget_item SET major_category={ph},minor_category={ph} "
                      f"WHERE major_category={ph} AND minor_category={ph}", (*target, major, minor))
        repo._execute(f"DELETE FROM budget_category WHERE category_id={ph}", (category_id,))


def _replace_everywhere(repo, old: str, new: str) -> None:
    for table in ("vendor_master", "vendor_rule"):
        _replace_value(repo, table, old, new)
    for (value,) in repo._execute("SELECT category FROM share_exclusion"):
        if match_key(value) == match_key(old):
            repo._execute(f"DELETE FROM share_exclusion WHERE category={repo.ph}", (value,))
            repo._execute(repo._ignore_insert("share_exclusion", ("category",)), (new,))


def rename_major(repo, old, new) -> None:
    new = _clean(new)

    def work():
        current = _major(repo, old)
        if match_key(new) != match_key(current) and match_key(new) in map(match_key, budget.major_categories(repo)):
            _fail("a major category with that name already exists")
        ph = repo.ph
        repo._execute(f"UPDATE major_category SET name={ph} WHERE name={ph}", (new, current))
        repo._execute(f"UPDATE category_map SET major_name={ph} WHERE major_name={ph}", (new, current))
        if new != current:
            _repoint_pairs(repo, "major_category", current, new)
            _replace_everywhere(repo, current, new)
    _transaction(repo, work)


def delete_major(repo, name, move_to=None) -> None:
    """Refused while items or minor categories use it, unless they are moved to another major."""
    def work():
        current = _major(repo, name)
        ph = repo.ph
        used = (any(match_key(m) == match_key(current) for (m,) in
                    repo._execute("SELECT major_category FROM budget_item"))
                or repo._execute(f"SELECT 1 FROM category_map WHERE major_name={ph}", (current,)))
        if used:
            if move_to is None:
                _fail("category is in use: give a category to move its items to")
            target = _major(repo, move_to)
            if target == current:
                _fail("cannot move a category into itself")
            repo._execute(f"UPDATE category_map SET major_name={ph} WHERE major_name={ph}", (target, current))
            _repoint_pairs(repo, "major_category", current, target)
            _replace_everywhere(repo, current, target)
        repo._execute(f"DELETE FROM major_category WHERE name={ph}", (current,))
    _transaction(repo, work)


def add_minor(repo, name, major) -> None:
    name = _clean(name)

    def work():
        parent = _major(repo, major)
        if repo._execute(f"SELECT 1 FROM category_map WHERE minor_key={repo.ph}", (match_key(name),)):
            _fail("minor category already exists")
        repo._execute("INSERT INTO category_map (minor_key,minor_name,major_name) "
                      f"VALUES ({repo.ph},{repo.ph},{repo.ph})", (match_key(name), name, parent))
        repo._execute(repo._ignore_insert("budget_category", ("major_category", "minor_category")), (parent, name))
    _transaction(repo, work)


def update_minor(repo, name, new_name=None, major=None) -> None:
    """Rename a minor category and/or move it under another major."""
    def work():
        key, current, parent = _minor(repo, name)
        renamed = _clean(new_name) if new_name is not None else current
        target = _major(repo, major) if major is not None else parent
        ph = repo.ph
        if match_key(renamed) != key and repo._execute(
                f"SELECT 1 FROM category_map WHERE minor_key={ph}", (match_key(renamed),)):
            _fail("a minor category with that name already exists")
        repo._execute(f"UPDATE category_map SET minor_key={ph},minor_name={ph},major_name={ph} WHERE minor_key={ph}",
                      (match_key(renamed), renamed, target, key))
        if renamed != current:
            _repoint_pairs(repo, "minor_category", current, renamed)
            if match_key(current) not in map(match_key, budget.major_categories(repo)):
                _replace_everywhere(repo, current, renamed)
    _transaction(repo, work)


def delete_minor(repo, name) -> None:
    def work():
        key, current, _ = _minor(repo, name)
        if any(match_key(m) == key for (m,) in repo._execute("SELECT minor_category FROM budget_item")):
            _fail("budget items use this minor category")
        repo._execute(f"DELETE FROM category_map WHERE minor_key={repo.ph}", (key,))
    _transaction(repo, work)
