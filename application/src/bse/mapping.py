"""Vendor/category master table, unmatched-item round trip and the budget transaction table."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import openpyxl
from openpyxl.styles import Font

from . import headings
from .errors import BseError
from .privacy.hasher import PiiHasher
from .privacy.rules import builtin_rules, region_rules, user_rules
from .privacy.scanner import PiiScanner
from .settings import load_keys

UNMATCHED_FOLDER = "Unmatched Items"
UNMATCHED_HEADERS = ("Transaction Name", "Vendor Name", "Category")
_MAX_BYTES = 10 * 1024 * 1024


def match_key(text) -> str:
    """Excel TRIM + case-insensitive MATCH, as used by the manual workbook."""
    return " ".join(str(text or "").split()).casefold()


def _clean(value):
    """Cell text, or None for blanks and placeholders. Spacing is preserved."""
    if value is None or str(value).strip() in ("", "-", "0", "#N/A"):
        return None
    return str(value)


def _stored(description: str, scanner) -> str:
    """Never keep in the master what the statement loader would have redacted."""
    if scanner is None:
        return description
    stripped = description.strip()
    scanned = scanner.scan(stripped, force_redact=True).text
    return description if scanned == stripped else scanned


def _open(path, **kw):
    path = Path(path)
    if not path.is_file() or path.stat().st_size > _MAX_BYTES:
        raise BseError("E-FILE-FORMAT", "workbook missing or too large")
    try:
        return openpyxl.load_workbook(path, data_only=True, **kw)
    except Exception:  # noqa: BLE001 - messages can echo cell values
        raise BseError("E-FILE-FORMAT", "cannot read workbook") from None


def find_period_sheet(wb):
    return next(
        (ws for ws in wb.worksheets if str(ws["A8"].value or "").strip().upper() == "DATA MOV."),
        None,
    )


def build_scanner(settings, ctx, environ=None) -> PiiScanner:
    """The same redaction rules the statement loader applies to descriptions."""
    keys = load_keys(environ)
    hasher = PiiHasher(keys.hmac_key, keys.hmac_key_id, settings.hashing["token_hex_len"])
    rules = (
        builtin_rules() + region_rules(ctx.region_pack.rules) + user_rules(settings.user_rules_file)
    )
    return PiiScanner(rules, hasher, settings.pii["action"], settings.pii["seed_min_part_len"])


def _transaction(repo, work):
    repo.begin()
    try:
        result = work()
        repo.commit()
        return result
    except BaseException:
        repo.rollback()
        raise


def seed_from_workbook(repo, path, scanner=None) -> dict:
    """Load Conversion Ranges, Ignore List, Budget Link budgets and period adjustments."""
    wb = _open(path)
    if "Conversion Ranges" not in wb.sheetnames:
        raise BseError("E-FILE-FORMAT", "workbook has no 'Conversion Ranges' tab")
    headings.remove_added(wb["Conversion Ranges"])  # a generated report may be used as the source
    ph = repo.ph
    master, ignore = [], []
    for row in wb["Conversion Ranges"].iter_rows(min_row=2, max_col=7, values_only=True):
        normalized_row = tuple(row) + (None,) * (7 - len(row))
        name, vendor, category, fb_vendor, fb_category, _, skip = normalized_row
        if _clean(skip):
            ignore.append(str(skip).strip())
        if _clean(name):
            master.append(
                (
                    str(name),
                    _clean(vendor) or _clean(fb_vendor),
                    _clean(category) or _clean(fb_category),
                )
            )

    has_ignore_list = any(
        match_key(value) == "ignore list"
        for row in wb["Conversion Ranges"].iter_rows(max_row=2, values_only=True)
        for value in row
    )
    rules = []
    for ws in wb.worksheets:
        if match_key(ws["A1"].value) == "keyword / pattern":
            rules = [
                (str(r[0]), _clean(r[1]), _clean(r[2]))
                for r in ws.iter_rows(min_row=2, max_col=3, values_only=True)
                if _clean(r[0])
            ]

    adjustments, dates = [], []
    period = find_period_sheet(wb)
    if period is not None:
        in_adjustments = False
        for row in period.iter_rows(min_row=9, max_col=6, values_only=True):
            if str(row[0] or "").strip() == "Totals":
                break
            if isinstance(row[0], (date, datetime)):
                dates.append(row[0].strftime("%Y-%m-%d"))
            if str(row[2] or "").strip() == "Adjustments":
                in_adjustments = True
            elif in_adjustments and _clean(row[2]) and isinstance(row[5], (int, float)):
                adjustments.append((str(row[2]), round(row[5] * 100)))

    def work():
        repo._execute("DELETE FROM vendor_master")
        if has_ignore_list:  # a generated report has no such column: keep the stored list
            repo._execute("DELETE FROM vendor_ignore")
        for order, (name, vendor, category) in enumerate(master):
            stored = _stored(name, scanner)
            repo._execute(
                "INSERT INTO vendor_master (sort_order,description,match_key,vendor_name,category) "
                f"VALUES ({ph},{ph},{ph},{ph},{ph})",
                (order, stored, match_key(stored), vendor, category),
            )
        for pattern in dict.fromkeys(ignore) if has_ignore_list else ():
            repo._execute(f"INSERT INTO vendor_ignore (pattern) VALUES ({ph})", (pattern,))
        repo._execute("DELETE FROM vendor_rule")
        for number, row in enumerate(rules):
            repo._execute(
                "INSERT INTO vendor_rule (line_no,pattern,vendor_name,category) "
                f"VALUES ({ph},{ph},{ph},{ph})",
                (number, *row),
            )
        if adjustments and dates:
            end = max(dates)
            repo._execute(f"DELETE FROM period_adjustment WHERE period_end={ph}", (end,))
            for number, (name, amount) in enumerate(adjustments):
                repo._execute(
                    "INSERT INTO period_adjustment (row_no,period_end,description,amount_minor) "
                    f"VALUES ({ph},{ph},{ph},{ph})",
                    (number, end, _stored(name, scanner), amount),
                )

    _transaction(repo, work)
    return {
        "master": len(master),
        "ignore": len(ignore),
        "rules": len(rules),
        "adjustments": len(adjustments),
    }


def master_rows(repo) -> list[tuple]:
    return repo._execute(
        "SELECT description,vendor_name,category FROM vendor_master ORDER BY sort_order"
    )


def ignore_patterns(repo) -> list[str]:
    return [r[0] for r in repo._execute("SELECT pattern FROM vendor_ignore ORDER BY pattern")]


def lookup(repo) -> dict:
    found: dict[str, tuple] = {}
    for description, vendor, category in master_rows(repo):
        key = match_key(description)
        if key not in found or found[key] == (None, None):
            found[key] = (vendor, category)
    return found


def rules(repo) -> list[tuple]:
    return repo._execute("SELECT pattern,vendor_name,category FROM vendor_rule ORDER BY line_no")


def _has_bank_map(repo) -> bool:
    try:
        repo._execute("SELECT 1 FROM bank_vendor_map LIMIT 1")
        return True
    except Exception:  # noqa: BLE001 - a database that is not migrated yet
        return False


def set_bank_mapping(repo, source: str, description: str, vendor: str, category: str) -> None:
    ph, key = repo.ph, match_key(description)
    repo._execute(
        f"DELETE FROM bank_vendor_map WHERE source={ph} AND match_key={ph}", (source, key)
    )
    repo._execute(
        "INSERT INTO bank_vendor_map (source,match_key,description,vendor_name,category) "
        f"VALUES ({ph},{ph},{ph},{ph},{ph})",
        (source, key, description, vendor, category),
    )


def _onboarded_sources(repo, key: str) -> list[str]:
    """The banks a description's transactions belong to, only if every one of them is onboarded."""
    if not _has_bank_map(repo):
        return []
    onboarded = {r[0] for r in repo._execute("SELECT DISTINCT source FROM bank_account_profile")}
    found = {
        s
        for d, s in repo._execute("SELECT description,source FROM statement_transaction")
        if match_key(d) == key
    }
    return sorted(found) if found and found <= onboarded else []


def resolver(repo):
    """f(description, source=None) -> (vendor, category).

    The transaction's bank mapping comes first, then the first keyword rule contained in the description, then
    the shared master.
    """
    by_bank = (
        {
            (s, k): (v, c)
            for s, k, v, c in repo._execute(
                "SELECT source,match_key,vendor_name,category FROM bank_vendor_map"
            )
        }
        if _has_bank_map(repo)
        else {}
    )
    master = lookup(repo)
    keyword_rules = [(match_key(p), v, c) for p, v, c in rules(repo)]

    def resolve(description, source=None):
        if (source, match_key(description)) in by_bank:
            return by_bank[(source, match_key(description))]
        vendor, category = master.get(match_key(description), (None, None))
        text = match_key(description)
        for pattern, rule_vendor, rule_category in keyword_rules:
            if pattern in text:
                return rule_vendor or vendor, rule_category or category
        return vendor, category

    return resolve


def set_rule(repo, pattern, vendor, category) -> None:
    """Add a keyword rule, or change the one with the same keyword (its order is kept)."""
    pattern, vendor, category = (str(v or "").strip() for v in (pattern, vendor, category))
    if not (pattern and vendor and category):
        raise BseError("E-BUDGET-CATEGORY", "a rule needs a keyword, a merchant and a category")
    ph = repo.ph
    existing = next((p for p, _, _ in rules(repo) if match_key(p) == match_key(pattern)), None)
    if existing is not None:
        repo._execute(
            f"UPDATE vendor_rule SET vendor_name={ph},category={ph} WHERE pattern={ph}",
            (vendor, category, existing),
        )
    else:
        order = repo._execute("SELECT COALESCE(MAX(line_no),-1)+1 FROM vendor_rule")[0][0]
        repo._execute(
            f"INSERT INTO vendor_rule (line_no,pattern,vendor_name,category) VALUES ({ph},{ph},{ph},{ph})",
            (order, pattern, vendor, category),
        )


def delete_rule(repo, pattern) -> None:
    existing = [p for p, _, _ in rules(repo) if match_key(p) == match_key(pattern)]
    if not existing:
        raise BseError("E-BUDGET-CATEGORY", "no rule with that keyword")
    repo._execute(f"DELETE FROM vendor_rule WHERE pattern={repo.ph}", (existing[0],))


def unmatched(repo, date_from: str, date_to: str) -> tuple[list[str], list[str]]:
    """(not in the master at all, every description lacking vendor or category) for a period."""
    ph = repo.ph
    known = {match_key(r[0]) for r in master_rows(repo)}
    skip = [match_key(p) for p in ignore_patterns(repo)]
    resolve = resolver(repo)
    new, incomplete, seen = [], [], set()
    for description, source in repo._execute(
        "SELECT description,source FROM statement_transaction "
        f"WHERE movement_date BETWEEN {ph} AND {ph} ORDER BY movement_date,row_no",
        (date_from, date_to),
    ):
        key = match_key(description)
        vendor, category = resolve(description, source)
        if key in seen or any(p in key for p in skip) or (vendor and category):
            continue
        seen.add(key)
        incomplete.append(description)
        if key not in known:
            new.append(description)
    return new, incomplete


def set_text(cell, value) -> None:
    """Write bank-supplied text as text, never as a formula."""
    cell.value = value
    if isinstance(value, str) and value.startswith("="):
        cell.data_type = "s"


def write_unmatched(repo, descriptions: list[str], path: Path) -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = UNMATCHED_FOLDER
    ws.append(UNMATCHED_HEADERS)
    mapping = lookup(repo)
    for number, description in enumerate(descriptions, start=2):
        vendor, category = mapping.get(match_key(description), (None, None))
        for column, value in enumerate((description, vendor, category), start=1):
            set_text(ws.cell(number, column), value)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for column, width in zip("ABC", (38, 28, 24), strict=False):
        ws.column_dimensions[column].width = width
    ws["E1"] = "Fill in Vendor Name and Category, then drop this file into inbox/unmatched_items."
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    path.chmod(0o600)
    return path


def import_corrections(repo, path, scanner=None) -> dict:
    """Update the master from a corrected unmatched workbook. Incomplete rows are skipped."""
    ws = _open(path).active
    rows = list(ws.iter_rows(max_col=3, values_only=True))
    if (
        ws.title != UNMATCHED_FOLDER
        or not rows
        or tuple(str(v or "").strip() for v in rows[0]) != UNMATCHED_HEADERS
    ):
        raise BseError("E-FILE-FORMAT", "not an unmatched items workbook")
    ph = repo.ph

    def work():
        updated = skipped = 0
        for name, vendor, category in rows[1:]:
            if not _clean(name):
                continue
            if not (_clean(vendor) and _clean(category)):
                skipped += 1
                continue
            stored = _stored(str(name), scanner)
            key = match_key(stored)
            owners = _onboarded_sources(repo, key)
            if owners:  # an onboarded bank keeps its own mapping
                for owner in owners:
                    set_bank_mapping(repo, owner, stored, str(vendor), str(category))
                updated += 1
                continue
            if repo._execute(f"SELECT 1 FROM vendor_master WHERE match_key={ph}", (key,)):
                repo._execute(
                    f"UPDATE vendor_master SET vendor_name={ph},category={ph} WHERE match_key={ph}",
                    (str(vendor), str(category), key),
                )
            else:
                order = repo._execute("SELECT COALESCE(MAX(sort_order),-1)+1 FROM vendor_master")[
                    0
                ][0]
                repo._execute(
                    "INSERT INTO vendor_master (sort_order,description,match_key,vendor_name,category) "
                    f"VALUES ({ph},{ph},{ph},{ph},{ph})",
                    (order, stored, key, str(vendor), str(category)),
                )
            updated += 1
        return {"updated": updated, "skipped": skipped}

    return _transaction(repo, work)


def import_bank_mapping(repo, source: str, path, scanner=None) -> int:
    """Load one bank's description mapping from a workbook with the unmatched-items headings."""
    rows = list(_open(path).active.iter_rows(max_col=3, values_only=True))
    if not rows or tuple(str(v or "").strip() for v in rows[0]) != UNMATCHED_HEADERS:
        raise BseError(
            "E-FILE-FORMAT", "expected the headings Transaction Name, Vendor Name, Category"
        )

    def work():
        saved = 0
        for name, vendor, category in rows[1:]:
            if _clean(name) and _clean(vendor) and _clean(category):
                set_bank_mapping(
                    repo, source, _stored(str(name), scanner), str(vendor), str(category)
                )
                saved += 1
        return saved

    return _transaction(repo, work)
