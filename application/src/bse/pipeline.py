"""M9: orchestration of one extract run (HLD 5.3). Fail closed; the load is atomic; no PII in any output."""
from __future__ import annotations

import contextlib
import shutil
import uuid
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from . import __version__, logs
from .audit import AuditLogger, current_actor
from .backup import backup_database
from .bank import enrol, resolve_bank, source_hash, verify_account
from .context import SourceContext, build_context
from .errors import BseError
from .onboarding import settings_for_statement
from .parsing.dates import parse_local_datetime, parse_period
from .parsing.header_block import extract_header_block
from .parsing.money import parse_money
from .parsing.table import parse_table, verify_headings
from .persistence import open_repository
from .persistence.base import utc_now
from .privacy.hasher import PiiHasher
from .privacy.rules import builtin_rules, region_rules, user_rules
from .privacy.scanner import Finding, PiiScanner
from .reader import check_file, locate, read_rows, sha256_file
from .settings import Settings, load_keys
from .validation import check_currency, outside_period, reconcile

MONEY_FIELDS = ("overdraft_limit", "unavailable_balance", "reserved_balance", "authorised_balance",
                "available_balance")


@dataclass
class RunResult:
    run_id: str
    status: str                      # COMPLETED | DUPLICATE | REJECTED | FAILED | DRY_RUN
    code: str = ""
    rows_read: int = 0
    rows_loaded: int = 0
    pii_findings: int = 0
    duplicate_rows: int = 0
    duplicate_row_numbers: list[int] = field(default_factory=list)
    warnings: dict = field(default_factory=dict)
    exit_code: int = 0
    period_from: str = ""            # ISO dates from the statement header; empty when unreadable
    period_to: str = ""

    def summary(self) -> str:
        w = " ".join(f"{k}={v}" for k, v in sorted(self.warnings.items())) or "none"
        return (f"run_id={self.run_id} status={self.status} code={self.code or '-'} rows_read={self.rows_read} "
                f"rows_loaded={self.rows_loaded} duplicate_rows={self.duplicate_rows} "
                f"pii_findings={self.pii_findings} warnings: {w}")


def _ident(value) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _move_private(src: Path, dest_dir: Path, name: str) -> Path:
    dest_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    dest = dest_dir / name
    shutil.move(str(src), str(dest))
    with contextlib.suppress(OSError):
        dest.chmod(0o600)
    return dest


def _unique_terminal_name(directory: Path, name: str, run_id: str) -> str:
    if not (directory / name).exists():
        return name
    return f"{name}.{run_id}"


def _find_period(rows: list, profile, locale) -> tuple[str, str]:
    """Best effort, so that a file rejected by a later check can still be named by its dates."""
    for row in rows[:profile.header_row - 1]:
        for cell in row:
            try:
                start, end = parse_period(cell, profile.period_regex, locale)
            except BseError:
                continue
            return start.isoformat(), end.isoformat()
    return "", ""


def _error_name(path: Path, period_from: str, period_to: str, run_id: str) -> str:
    dates = f"{period_from}_to_{period_to}" if period_from and period_to else "unknown-dates"
    stem = path.stem.encode("utf-8")[:80].decode("utf-8", "ignore")  # leave room within file-system name limits
    return f"{stem}_{dates}_{run_id}{path.suffix}.error"


def _quarantine(path: Path, qdir: Path, run_id: str, code: str, period_from: str = "", period_to: str = "") -> None:
    error_name = _error_name(path, period_from, period_to, run_id)
    dest = _move_private(path, qdir, error_name)
    reason_name = f"{error_name}.reason"
    (qdir / reason_name).write_text(code + "\n", encoding="utf-8")
    with contextlib.suppress(OSError):
        (qdir / reason_name).chmod(0o600)
    del dest


def _after_success(path: Path | None, settings: Settings, run_id: str) -> None:
    if path is None or not path.exists():
        return
    rule = settings.files["after_success"]
    if rule == "delete":
        path.unlink()
    elif rule == "archive":
        _move_private(path, Path(settings.files["archive"]), f"{run_id}.xlsx")


def run_extract(settings: Settings, ctx: SourceContext, file_arg: str, *, dry_run: bool = False,
                defer_file_routing: bool = False, environ=None,
                bank: str | None = None, enrol_account: bool = False, onboarding: bool = False) -> RunResult:
    run_id = str(uuid.uuid4())
    warnings: Counter = Counter()
    for w in settings.warnings + ctx.warnings:
        warnings[w] += 1

    keys = load_keys(environ)                                  # E-KEY-* before anything is read
    hasher = PiiHasher(keys.hmac_key, keys.hmac_key_id, settings.hashing["token_hex_len"])
    bank_name = resolve_bank(settings.banks, bank)             # E-CFG-BANK before anything is read
    source = source_hash(hasher, bank_name)
    expected_account = None
    if not onboarding:                                         # each account may have its own currency and layout
        own, expected_account = settings_for_statement(settings, bank_name, source, file_arg, hasher, environ)
        if own.source != settings.source:
            settings, ctx = own, build_context(own)
    dry_run = dry_run or enrol_account                         # registering an account loads nothing
    urules = user_rules(settings.user_rules_file)              # E-PII-* before anything is read
    rules = builtin_rules() + region_rules(ctx.region_pack.rules) + urules
    scanner = PiiScanner(rules, hasher, settings.pii["action"], settings.pii["seed_min_part_len"])

    repo = open_repository(settings.database, environ)
    result = RunResult(run_id=run_id, status="FAILED")
    path: Path | None = None
    sha = "unavailable"
    file_name = "unavailable"
    try:
        repo.check_schema()
        audit = AuditLogger(repo, keys.audit_key, current_actor())
        digest = settings.digest({"profile": ctx.profile.version, "region_pack": ctx.region_pack.version,
                                  "currency_table": ctx.currency_table_date,
                                  "user_rules": sorted(r.rule_id for r in urules)})
        base = {"env": settings.env, "profile_id": ctx.profile.profile_id, "profile_version": ctx.profile.version,
                "region": ctx.region_code, "currency": ctx.currency.code, "settings_digest": digest}
        audit.event("RUN_STARTED", run_id, base)
        if not dry_run:
            repo.insert_run({
                "run_id": run_id, "started_at": utc_now(), "environment": settings.env, "app_version": __version__,
                "profile_id": ctx.profile.profile_id, "profile_version": ctx.profile.version,
                "region_code": ctx.region_code, "currency_code": ctx.currency.code, "settings_digest": digest,
                "hmac_key_id": hasher.key_id, "input_file_sha256": sha, "input_file_name": file_name,
                "status": "RUNNING"})

        def finish(status: str, code: str = "", event: str = "") -> None:
            result.status, result.code = status, code
            result.warnings = dict(warnings)
            if not dry_run:
                repo.update_run(run_id, finished_at=utc_now(), status=status, reason_code=code or None,
                                rows_read=result.rows_read, rows_loaded=result.rows_loaded,
                                warnings=sum(warnings.values()), pii_findings=result.pii_findings,
                                input_file_sha256=sha, input_file_name=file_name)
            audit.event(event, run_id, {**base, "status": status, "code": code or None, "file_sha256": sha,
                                        "rows_read": result.rows_read, "rows_loaded": result.rows_loaded,
                                        "duplicate_rows": result.duplicate_rows,
                                        "duplicate_row_numbers": result.duplicate_row_numbers,
                                        "warnings": sum(warnings.values()), "pii_findings": result.pii_findings})
            logs.log("INFO", "run_finished", run_id=run_id, status=status, code=code or None,
                     rows_read=result.rows_read, rows_loaded=result.rows_loaded, pii_findings=result.pii_findings)

        try:
            path = locate(file_arg, Path(settings.files["inbox"]))
            check_file(path, settings.limits)
            sha = sha256_file(path)
            file_name = scanner.scan(path.name).text            # rule-based scrub; names are re-scrubbed below
            rows = read_rows(path, settings.limits, ctx.profile.header_row)
            result.period_from, result.period_to = _find_period(rows, ctx.profile, ctx.locale)
            verify_headings(rows, ctx)
            fields, unknown = extract_header_block(rows, ctx.profile)
            warnings["W-LAYOUT-UNKNOWN-LABEL"] += unknown
            check_currency(fields["currency_code"], ctx.currency.code)

            table, numeric_cells = parse_table(rows, ctx, settings.limits["max_description_chars"])
            result.rows_read = len(table)
            warnings["W-PARSE-NUMERIC-CELL"] += numeric_cells
            exp, loc = ctx.currency.exponent, ctx.locale
            balances = {"ledger_balance": parse_money(fields["ledger_balance"], exp, loc, field="ledger_balance")}
            for name in MONEY_FIELDS:
                balances[name] = parse_money(fields.get(name), exp, loc, optional=True, field=name)
            period_from, period_to = parse_period(fields["period_text"], ctx.profile.period_regex, loc)
            queried = fields.get("queried_at")
            queried_at = parse_local_datetime(queried, loc) if queried not in (None, "") else None

            holder, account = str(fields["holder_name"]).strip(), _ident(fields["account_number"])
            if not holder or not account:
                raise BseError("E-LAYOUT-MISSING-LABEL", "holder name or account number is empty")
            account_hash = hasher.hash_field("account_number", account)
            if expected_account and account_hash != expected_account:
                raise BseError("E-BANK-MISMATCH", "this is not the account whose folder the file is in")
            holder_hash = hasher.hash_field("holder_name", holder)
            scanner.add_seed_name(holder)
            scanner.add_seed_account(account)
            file_name = scanner.scan(path.name).text            # now also catches the holder name

            header_findings: list[tuple[str, Finding]] = []
            texts = {}
            for name in ("branch_name", "product_name"):
                raw = fields.get(name)
                if raw in (None, ""):
                    texts[name] = None
                    continue
                res = scanner.scan(str(raw).strip())
                texts[name] = res.text
                header_findings += [(name, f) for f in res.findings]

            txns, findings = [], []
            for t in table:
                res = scanner.scan(t.description, force_redact=True)
                txns.append({
                    "row_no": t.row_no, "movement_date": t.movement_date.isoformat(),
                    "value_date": t.value_date.isoformat(), "description": res.text,
                    "amount_minor": t.amount_minor, "ledger_balance_minor": t.ledger_balance_minor,
                    "pii_flag": 1 if res.findings else 0, "source": source,
                    "row_fingerprint": hasher.fingerprint([t.movement_date.isoformat(), t.value_date.isoformat(),
                                                           res.text, t.amount_minor, t.ledger_balance_minor])})
                findings.append(res.findings)
            result.pii_findings = sum(len(f) for f in findings) + len(header_findings)

            if not enrol_account:
                verify_account(repo, source, account_hash, holder_hash, single_bank=len(settings.banks) == 1,
                               required=settings.security["require_enrolled_account"])

            mode = settings.validation["reconcile"]
            if mode != "off":
                bad = reconcile(table, ctx.profile.row_order)
                if bad and mode == "reject":
                    raise BseError("E-RECON", f"{bad} rows do not follow the running balance")
                warnings["W-RECON-MISMATCH"] += bad
            mode = settings.validation["period"]
            if mode != "off":
                out = outside_period(table, period_from, period_to)
                if out and mode == "reject":
                    raise BseError("E-PERIOD", f"{out} rows are outside the statement period")
                warnings["W-PERIOD-OUTSIDE"] += out
            warnings = Counter({k: v for k, v in warnings.items() if v})

            if dry_run:
                if enrol_account:  # only a statement that passed every check registers its account
                    backup_database(settings.database, "enrol")
                    enrol(repo, source, account_hash, holder_hash, utc_now())
                finish("DRY_RUN", event="RUN_DRY")
                return result

            def iso_date(value):
                return value.isoformat() if hasattr(value, "isoformat") else str(value)

            existing = Counter(
                (iso_date(movement), iso_date(value), description, amount)
                for movement, value, description, amount, stored in repo.transaction_keys(
                    account_hash, period_from.isoformat(), period_to.isoformat(), ctx.currency.code)
                if stored in (None, source)          # rows not yet backfilled match any bank
            )
            overlapping = sum(existing.values())
            kept_txns, kept_findings = [], []
            for txn, finding in zip(txns, findings, strict=False):
                key = (txn["movement_date"], txn["value_date"], txn["description"], txn["amount_minor"])
                if existing[key]:
                    existing[key] -= 1
                    result.duplicate_rows += 1
                    result.duplicate_row_numbers.append(txn["row_no"])
                else:
                    kept_txns.append(txn)
                    kept_findings.append(finding)
            if result.duplicate_rows:
                warnings["W-DUPLICATE-ROWS"] += result.duplicate_rows
            if overlapping and not result.duplicate_rows and settings.security["require_enrolled_account"]:
                raise BseError("E-BANK-HISTORY", "the file covers dates already loaded but contains none of them")
            if not kept_txns:
                finish("DUPLICATE", event="RUN_DUPLICATE")
                if not defer_file_routing:
                    _after_success(path, settings, run_id)
                return result
            txns, findings = kept_txns, kept_findings

            statement_id = str(uuid.uuid4())
            backup_database(settings.database, "load")  # only now is data about to change
            repo.begin()
            try:
                repo.upsert_heading_map(ctx.profile.profile_id, ctx.profile.columns)
                repo.insert_statement({
                    "statement_id": statement_id, "run_id": run_id, "region_code": ctx.region_code,
                    "currency_code": ctx.currency.code, "account_hash": account_hash, "holder_hash": holder_hash,
                    "hmac_key_id": hasher.key_id, "branch_name": texts["branch_name"],
                    "product_name": texts["product_name"], "period_from": period_from.isoformat(),
                    "period_to": period_to.isoformat(), "queried_at": queried_at,
                    "source_timezone": loc.timezone,
                    "ledger_balance_minor": balances["ledger_balance"],
                    "overdraft_limit_minor": balances["overdraft_limit"],
                    "unavailable_balance_minor": balances["unavailable_balance"],
                    "reserved_balance_minor": balances["reserved_balance"],
                    "authorised_balance_minor": balances["authorised_balance"],
                    "available_balance_minor": balances["available_balance"]})
                for name, f in header_findings:
                    _insert_finding(repo, statement_id, None, name, f)
                for txn, fl in zip(txns, findings, strict=False):
                    tid = repo.insert_transaction({**txn, "statement_id": statement_id})
                    for f in fl:
                        _insert_finding(repo, statement_id, tid, "description", f)
                repo.commit()
            except BaseException:
                repo.rollback()
                raise
            result.rows_loaded = len(txns)
            finish("COMPLETED", event="RUN_COMPLETED")
            if not defer_file_routing:
                _after_success(path, settings, run_id)
            return result

        except BseError as exc:
            repo_failed = exc.is_db
            if (not defer_file_routing and not repo_failed and exc.quarantine and path is not None
                    and not dry_run and path.exists()):
                try:
                    _quarantine(path, Path(settings.files["quarantine"]), run_id, exc.code,
                                result.period_from, result.period_to)
                except OSError:
                    logs.log("ERROR", "quarantine_failed", run_id=run_id, code=exc.code)
            result.exit_code = exc.exit_code
            warnings = Counter({k: v for k, v in warnings.items() if v})
            finish("FAILED" if repo_failed else "REJECTED", exc.code,
                   "RUN_FAILED" if repo_failed else "RUN_REJECTED")
            return result
        except Exception as exc:  # noqa: BLE001 - never print messages or tracebacks: they can echo cell values
            logs.log("ERROR", "internal_error", run_id=run_id, exception_type=type(exc).__name__)
            result.exit_code = 1
            try:
                finish("FAILED", "E-INTERNAL", "RUN_FAILED")
            except Exception:  # noqa: BLE001
                result.status, result.code = "FAILED", "E-INTERNAL"
            return result
    finally:
        repo.close()


def _insert_finding(repo, statement_id: str, transaction_id, field_name: str, f: Finding) -> None:
    repo.insert_finding({"statement_id": statement_id, "transaction_id": transaction_id, "field_name": field_name,
                         "rule_id": f.rule_id, "rule_source": f.source, "category": f.category,
                         "span_start": f.start, "span_end": f.end, "action": f.action, "token": f.token})
