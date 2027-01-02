"""Budget version history: record what changed, and rebuild the budget that applied on a date.

Every version stores only the entries that changed, each with its full new value, so the state at any
version is the last value of every entry up to it. No before/after totals are stored.
"""

from __future__ import annotations

import calendar
import contextlib
import json
import sqlite3
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path

from . import budget
from .errors import BseError
from .persistence.sqlite import SqliteRepository

START = "0000-01-01"
# entity: (table, key columns, value columns). Categories are read separately to store parents by name.
TABLES = {
    "item": (
        "budget_item",
        ("plan", "description", "major_category", "minor_category"),
        ("payment_frequency", "amount_per_frequency_minor", "currency_code", "active"),
    ),
    "income": ("budget_income", ("description", "currency_code"), ("amount_minor", "active")),
    "plan": ("budget_plan", ("plan",), ("sort_order", "usd_per_eur")),
    "category_sharing": ("category_sharing", ("category_key",), ("multiplier",)),
    "item_sharing": ("item_sharing", ("major_key", "item_key"), ("multiplier",)),
    "share_exclusion": ("share_exclusion", ("category",), ()),
}


def current_state(repo) -> dict[tuple[str, str], dict]:
    state = {}
    for entity, (table, keys, values) in TABLES.items():
        for row in repo._execute(f"SELECT {','.join(keys + values)} FROM {table}"):
            state[(entity, json.dumps(list(row[: len(keys)]), ensure_ascii=False))] = dict(
                zip(keys + values, row, strict=False)
            )
    for category_id, name, key, parent, order in repo._execute(
        "SELECT c.category_id,c.name,c.name_key,p.name_key,c.sort_order FROM category c "
        "LEFT JOIN category p ON p.category_id=c.parent_id"
    ):
        state[("category", json.dumps([key], ensure_ascii=False))] = {
            "id": category_id,
            "name": name,
            "name_key": key,
            "parent": parent,
            "sort_order": order,
        }
    return state


def versions(repo) -> list[dict]:
    return [
        dict(
            zip(("seq", "version_id", "created_at", "effective_from", "reason"), row, strict=False)
        )
        for row in repo._execute(
            "SELECT seq,version_id,created_at,effective_from,reason FROM budget_version ORDER BY seq"
        )
    ]


def state_at(repo, seq: int | None = None) -> dict[tuple[str, str], dict]:
    """The budget as of a version (latest when seq is None)."""
    state = {}
    for entity, key, operation, data in repo._execute(
        "SELECT c.entity,c.entity_key,c.operation,c.data FROM budget_change c "
        f"JOIN budget_version v ON v.version_id=c.version_id WHERE v.seq<={repo.ph} ORDER BY v.seq",
        (seq if seq is not None else 2**62,),
    ):
        if operation == "delete":
            state.pop((entity, key), None)
        else:
            state[(entity, key)] = json.loads(data)
    return state


def version_at(repo, day: str) -> dict | None:
    """The version that applies on a day: the latest recorded one already in effect."""
    applying = [v for v in versions(repo) if v["effective_from"] <= day]
    return applying[-1] if applying else None


def _comparable(data: dict) -> dict:
    return {k: v for k, v in data.items() if k != "id"}  # a re-import alone is not a change


def record(repo, reason: str, now: datetime | None = None) -> str | None:
    """Store a new version if the budget differs from the last one. Returns its identifier."""
    now = now or datetime.now(timezone.utc)
    repo.begin()
    try:
        before, after = state_at(repo), current_state(repo)
        changes = [
            (e, k, "add" if (e, k) not in before else "update", json.dumps(v, ensure_ascii=False))
            for (e, k), v in after.items()
            if (e, k) not in before or _comparable(before[(e, k)]) != _comparable(v)
        ]
        changes += [(e, k, "delete", None) for e, k in before if (e, k) not in after]
        if not changes:
            repo.commit()
            return None
        existing = {v["version_id"] for v in versions(repo)}
        stamp = int(now.strftime("%Y%m%d%H%M%S%f"))
        while f"V{stamp}" in existing:
            stamp += 1
        version_id = f"V{stamp}"
        ph = repo.ph
        repo._execute(
            "INSERT INTO budget_version (version_id,created_at,effective_from,reason) "
            f"VALUES ({ph},{ph},{ph},{ph})",
            (
                version_id,
                now.isoformat(),
                now.astimezone().date().isoformat() if existing else START,
                reason,
            ),
        )
        for change in changes:
            repo._execute(
                "INSERT INTO budget_change (version_id,entity,entity_key,operation,data) "
                f"VALUES ({ph},{ph},{ph},{ph},{ph})",
                (version_id, *change),
            )
        repo.commit()
        return version_id
    except BaseException:
        repo.rollback()
        raise


def set_effective(repo, version_id: str, day: str) -> None:
    """Correct the day a version starts to apply, for a change entered late or early."""
    day = date.fromisoformat(day).isoformat()
    found = next((v for v in versions(repo) if v["version_id"] == version_id), None)
    if found is None or found["effective_from"] == START:
        raise BseError(
            "E-BUDGET-CATEGORY",
            "unknown version, or the first version (which applies from the start)",
        )
    repo._execute(
        f"UPDATE budget_version SET effective_from={repo.ph} WHERE version_id={repo.ph}",
        (day, version_id),
    )


def changes_of(repo, version_id: str) -> list[dict]:
    """Each change in a version with the value before and after it."""
    version = next((v for v in versions(repo) if v["version_id"] == version_id), None)
    if version is None:
        raise BseError("E-BUDGET-CATEGORY", "unknown budget version")
    before = state_at(repo, version["seq"] - 1)
    return [
        {
            "entity": e,
            "key": json.loads(k),
            "operation": op,
            "before": before.get((e, k)),
            "after": json.loads(data) if data else None,
        }
        for e, k, op, data in repo._execute(
            "SELECT entity,entity_key,operation,data FROM budget_change "
            f"WHERE version_id={repo.ph} ORDER BY entity,entity_key",
            (version_id,),
        )
    ]


def describe(change: dict) -> tuple[str, str, str]:
    """(entry name, value before, value after) in plain text."""

    def value(data):
        if data is None:
            return "-"
        if change["entity"] == "item":
            return f"{data['amount_per_frequency_minor'] / 100:.2f} {data['currency_code']} {data['payment_frequency']}"
        if change["entity"] == "income":
            return f"{data['amount_minor'] / 100:.2f} {data['currency_code']}"
        if change["entity"] == "category":
            return f"{data['name']} (under {data['parent'] or 'top'})"
        if "multiplier" in data:
            return "follows category" if data["multiplier"] is None else f"x{data['multiplier']:g}"
        return "set"

    name = " / ".join(str(part) for part in change["key"] if part != "")
    return f"{change['entity']}: {name}", value(change["before"]), value(change["after"])


def materialise(source: Path, state: dict, target: Path) -> Path:
    """A throw-away copy of the database whose budget tables hold the given state."""
    with (
        contextlib.closing(sqlite3.connect(source)) as original,
        contextlib.closing(sqlite3.connect(target)) as copy,
    ):
        original.backup(copy)
        copy.execute("PRAGMA foreign_keys = OFF")
        with copy:
            for table in [t for t, _, _ in TABLES.values()] + ["category"]:
                copy.execute(f"DELETE FROM {table}")
            categories = {d["name_key"]: d for (e, _), d in state.items() if e == "category"}
            ids = {key: number for number, key in enumerate(categories, start=1)}
            for key, data in categories.items():
                copy.execute(
                    "INSERT INTO category (category_id,name,name_key,parent_id,sort_order) "
                    "VALUES (?,?,?,?,?)",
                    (ids[key], data["name"], key, ids.get(data["parent"]), data["sort_order"]),
                )
            for (entity, _), data in state.items():
                if entity != "category":
                    table, keys, values = TABLES[entity]
                    columns = keys + values
                    copy.execute(
                        f"INSERT INTO {table} ({','.join(columns)}) "
                        f"VALUES ({','.join('?' * len(columns))})",
                        [data[c] for c in columns],
                    )
    return target


@contextlib.contextmanager
def _open(path: Path):
    repo = SqliteRepository(str(path))
    repo.connect()
    try:
        yield repo
    finally:
        repo.close()


def _month_end(month: str, limit: str) -> str:
    year, number = map(int, month.split("-"))
    return min(f"{month}-{calendar.monthrange(year, number)[1]:02d}", limit)


def _columns_for(old_nodes: list[dict], end_nodes: list[dict]):
    """f(old major name) -> the report column (major at the end version) it belongs to."""
    by_key = {n["key"]: n["root"] for n in end_nodes}
    end_by_id = {n["id"]: n["root"] for n in end_nodes}
    old = {n["name"]: n for n in old_nodes if not n["depth"]}
    return lambda name: by_key.get(old[name]["key"]) or end_by_id.get(old[name]["id"]) or name


class AsOf:
    """The budgets of the versions that applied in each month up to the report's end date."""

    def __init__(self, source: Path, folder: Path, end: str, plan: str | None):
        self.source, self.folder, self.end, self.plan = source, folder, end, plan
        with _open(source) as repo:
            self.version = version_at(repo, end)
        self.database = self._database(self.version)
        with _open(self.database) as repo:
            self.nodes = budget.tree(repo)
        self._months: dict[str, dict] = {}

    def _database(self, version: dict) -> Path:
        target = self.folder / f"{version['version_id']}.sqlite3"
        if not target.exists():
            with _open(self.source) as repo:
                state = state_at(repo, version["seq"])
            materialise(self.source, state, target)
        return target

    def month(self, month: str) -> dict:
        """Version, budget per report column and budgeted income for one month."""
        if month not in self._months:
            with _open(self.source) as repo:
                version = version_at(repo, _month_end(month, self.end))
            with _open(self._database(version)) as repo:
                nodes = budget.tree(repo)
                try:
                    rows = budget.category_budgets(repo, self.plan)
                except BseError:  # the chosen plan did not exist in that version
                    rows = budget.category_budgets(repo)
                income = repo._execute(
                    "SELECT currency_code,SUM(amount_minor) FROM budget_income "
                    "WHERE active=1 GROUP BY currency_code"
                )
            column = _columns_for(nodes, self.nodes)
            budgets: dict[str, float] = {}
            for row in rows:
                budgets[column(row["major"])] = (
                    budgets.get(column(row["major"]), 0.0) + row["budget"]
                )
            self._months[month] = {
                "version": version,
                "budgets": budgets,
                "income": ", ".join(f"{total / 100:.2f} {code}" for code, total in income) or "-",
            }
        return self._months[month]


@contextlib.contextmanager
def budget_as_of(database: Path, end: str | None, plan: str | None):
    """Yields an AsOf for a dated report, or None when no history applies (no end date or no versions)."""
    with tempfile.TemporaryDirectory(prefix="bse-budget-") as folder:
        with _open(database) as repo:
            known = bool(repo._execute("SELECT 1 FROM sqlite_master WHERE name='budget_version'"))
            if known:
                record(repo, "report")  # captures changes made outside the commands
                known = bool(versions(repo))
        yield AsOf(Path(database), Path(folder), end, plan) if known and end else None
