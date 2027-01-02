"""Orchestration for one statement extraction.

File: application/src/bse/pipeline.py
Module: bse.pipeline
Purpose: Parse, validate, anonymize, and persist one statement atomically.
Inputs: Application settings, source context, input path, and extraction options.
Outputs: A RunResult describing the extraction outcome.
"""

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

MONEY_FIELDS = (
    "overdraft_limit",
    "unavailable_balance",
    "reserved_balance",
    "authorised_balance",
    "available_balance",
)


@dataclass
class RunResult:
    run_id: str
    status: str  # COMPLETED | DUPLICATE | REJECTED | FAILED | DRY_RUN
    code: str = ""
    rows_read: int = 0
    rows_loaded: int = 0
    pii_findings: int = 0
    duplicate_rows: int = 0
    duplicate_row_numbers: list[int] = field(default_factory=list)
    warnings: dict = field(default_factory=dict)
    exit_code: int = 0
    period_from: str = ""  # ISO dates from the statement header; empty when unreadable
    period_to: str = ""

    def summary(self) -> str:
        w = " ".join(f"{k}={v}" for k, v in sorted(self.warnings.items())) or "none"
        return (
            f"run_id={self.run_id} status={self.status} code={self.code or '-'} rows_read={self.rows_read} "
            f"rows_loaded={self.rows_loaded} duplicate_rows={self.duplicate_rows} "
            f"pii_findings={self.pii_findings} warnings: {w}"
        )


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
    for row in rows[: profile.header_row - 1]:
        for cell in row:
            try:
                start, end = parse_period(cell, profile.period_regex, locale)
            except BseError:
                continue
            return start.isoformat(), end.isoformat()
    return "", ""


def _error_name(path: Path, period_from: str, period_to: str, run_id: str) -> str:
    dates = f"{period_from}_to_{period_to}" if period_from and period_to else "unknown-dates"
    stem = path.stem.encode("utf-8")[:80].decode(
        "utf-8", "ignore"
    )  # leave room within file-system name limits
    return f"{stem}_{dates}_{run_id}{path.suffix}.error"


def _quarantine(path: Path, qdir: Path, run_id: str, code: str, *periods) -> None:
    period_from = periods[0] if periods else ""
    period_to = periods[1] if len(periods) > 1 else ""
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


@dataclass
class _ExtractPreparation:
    """Prepared extraction dependencies shared by one run."""

    settings: Settings
    ctx: SourceContext
    dry_run: bool
    defer_file_routing: bool
    hasher: PiiHasher
    scanner: PiiScanner
    repo: object
    keys: object
    run_id: str
    warnings: Counter
    urules: list
    source: str
    expected_account: str | None
    bank_name: str
    enrol_account: bool


@dataclass
class _ExtractState:
    """Mutable file and result metadata carried through one extraction."""

    result: RunResult
    path: Path | None = None
    sha: str = "unavailable"
    file_name: str = "unavailable"


def _prepare_extract(
    settings: Settings, ctx: SourceContext, file_arg: str, options: dict
) -> _ExtractPreparation:
    """Prepare keys, privacy rules, bank context, and repository for an extract run."""
    dry_run = options.get("dry_run", False)
    defer_file_routing = options.get("defer_file_routing", False)
    environ = options.get("environ")
    bank = options.get("bank")
    enrol_account = options.get("enrol_account", False)
    onboarding = options.get("onboarding", False)
    run_id = str(uuid.uuid4())
    warnings: Counter = Counter()
    for warning in settings.warnings + ctx.warnings:
        warnings[warning] += 1
    keys = load_keys(environ)
    hasher = PiiHasher(keys.hmac_key, keys.hmac_key_id, settings.hashing["token_hex_len"])
    bank_name = resolve_bank(settings.banks, bank)
    source = source_hash(hasher, bank_name)
    expected_account = None
    if not onboarding:
        own, expected_account = settings_for_statement(
            settings, bank_name, source, file_arg, hasher, environ
        )
        if own.source != settings.source:
            settings, ctx = own, build_context(own)
    dry_run = dry_run or enrol_account
    urules = user_rules(settings.user_rules_file)
    rules = builtin_rules() + region_rules(ctx.region_pack.rules) + urules
    scanner = PiiScanner(rules, hasher, settings.pii["action"], settings.pii["seed_min_part_len"])
    repo = open_repository(settings.database, environ)
    return _ExtractPreparation(
        settings=settings,
        ctx=ctx,
        dry_run=dry_run,
        defer_file_routing=defer_file_routing,
        hasher=hasher,
        scanner=scanner,
        repo=repo,
        keys=keys,
        run_id=run_id,
        warnings=warnings,
        urules=urules,
        source=source,
        expected_account=expected_account,
        bank_name=bank_name,
        enrol_account=enrol_account,
    )


def run_extract(settings: Settings, ctx: SourceContext, file_arg: str, **options) -> RunResult:
    """Run one statement extraction and return its durable result."""
    prepared = _prepare_extract(settings, ctx, file_arg, options)
    return _run_prepared_extract(prepared, file_arg)


def _run_prepared_extract(prepared: _ExtractPreparation, file_arg: str) -> RunResult:
    """Execute a prepared extraction, including audit and failure handling."""
    settings = prepared.settings
    ctx = prepared.ctx
    repo = prepared.repo
    run_id = prepared.run_id
    state = _ExtractState(RunResult(run_id=run_id, status="FAILED"))
    try:
        repo.check_schema()
        audit = AuditLogger(repo, prepared.keys.audit_key, current_actor())
        digest = settings.digest(
            {
                "profile": ctx.profile.version,
                "region_pack": ctx.region_pack.version,
                "currency_table": ctx.currency_table_date,
                "user_rules": sorted(r.rule_id for r in prepared.urules),
            }
        )
        base = {
            "env": settings.env,
            "profile_id": ctx.profile.profile_id,
            "profile_version": ctx.profile.version,
            "region": ctx.region_code,
            "currency": ctx.currency.code,
            "settings_digest": digest,
        }
        audit.event("RUN_STARTED", run_id, base)
        if not prepared.dry_run:
            repo.insert_run(
                {
                    "run_id": run_id,
                    "started_at": utc_now(),
                    "environment": settings.env,
                    "app_version": __version__,
                    "profile_id": ctx.profile.profile_id,
                    "profile_version": ctx.profile.version,
                    "region_code": ctx.region_code,
                    "currency_code": ctx.currency.code,
                    "settings_digest": digest,
                    "hmac_key_id": prepared.hasher.key_id,
                    "input_file_sha256": state.sha,
                    "input_file_name": state.file_name,
                    "status": "RUNNING",
                }
            )

        def finish(status: str, code: str = "", event: str = "") -> None:
            state.result.status, state.result.code = status, code
            state.result.warnings = dict(prepared.warnings)
            if not prepared.dry_run:
                repo.update_run(
                    run_id,
                    finished_at=utc_now(),
                    status=status,
                    reason_code=code or None,
                    rows_read=state.result.rows_read,
                    rows_loaded=state.result.rows_loaded,
                    warnings=sum(prepared.warnings.values()),
                    pii_findings=state.result.pii_findings,
                    input_file_sha256=state.sha,
                    input_file_name=state.file_name,
                )
            audit.event(
                event,
                run_id,
                {
                    **base,
                    "status": status,
                    "code": code or None,
                    "file_sha256": state.sha,
                    "rows_read": state.result.rows_read,
                    "rows_loaded": state.result.rows_loaded,
                    "duplicate_rows": state.result.duplicate_rows,
                    "duplicate_row_numbers": state.result.duplicate_row_numbers,
                    "warnings": sum(prepared.warnings.values()),
                    "pii_findings": state.result.pii_findings,
                },
            )
            logs.log(
                "INFO",
                "run_finished",
                run_id=run_id,
                status=status,
                code=code or None,
                rows_read=state.result.rows_read,
                rows_loaded=state.result.rows_loaded,
                pii_findings=state.result.pii_findings,
            )

        try:
            _execute_statement_workflow(prepared, file_arg, state, finish)
            return state.result
        except BseError as exc:
            repo_failed = exc.is_db
            _quarantine_rejected_file(prepared, state, run_id, exc)
            state.result.exit_code = exc.exit_code
            prepared.warnings = Counter(
                {key: value for key, value in prepared.warnings.items() if value}
            )
            finish(
                "FAILED" if repo_failed else "REJECTED",
                exc.code,
                "RUN_FAILED" if repo_failed else "RUN_REJECTED",
            )
            return state.result
        except Exception as exc:
            logs.log("ERROR", "internal_error", run_id=run_id, exception_type=type(exc).__name__)
            state.result.exit_code = 1
            try:
                finish("FAILED", "E-INTERNAL", "RUN_FAILED")
            except Exception:
                state.result.status, state.result.code = "FAILED", "E-INTERNAL"
            return state.result
    finally:
        repo.close()


def _quarantine_rejected_file(
    prepared: _ExtractPreparation, state: _ExtractState, run_id: str, exc: BseError
) -> None:
    """Move a rejected input to quarantine when routing and error policy allow it."""
    if (
        prepared.defer_file_routing
        or exc.is_db
        or not exc.quarantine
        or state.path is None
        or prepared.dry_run
        or not state.path.exists()
    ):
        return
    try:
        _quarantine(
            state.path,
            Path(prepared.settings.files["quarantine"]),
            run_id,
            exc.code,
            state.result.period_from,
            state.result.period_to,
        )
    except OSError:
        logs.log("ERROR", "quarantine_failed", run_id=run_id, code=exc.code)


def _execute_statement_workflow(
    prepared: _ExtractPreparation, file_arg: str, state: _ExtractState, finish
) -> None:
    """Parse and load one statement, or finish it as a dry run or duplicate."""
    parsed = _parse_statement(prepared, file_arg, state)
    if not prepared.enrol_account:
        verify_account(
            prepared.repo,
            parsed["source"],
            parsed["account_hash"],
            parsed["holder_hash"],
            single_bank=len(prepared.settings.banks) == 1,
            required=prepared.settings.security["require_enrolled_account"],
        )
    _validate_statement(prepared, parsed)
    prepared.warnings = Counter({key: value for key, value in prepared.warnings.items() if value})
    if prepared.dry_run:
        if prepared.enrol_account:
            backup_database(prepared.settings.database, "enrol")
            enrol(
                prepared.repo,
                parsed["source"],
                parsed["account_hash"],
                parsed["holder_hash"],
                utc_now(),
            )
        finish("DRY_RUN", event="RUN_DRY")
        return
    existing = _existing_transaction_keys(prepared, parsed)
    overlapping = sum(existing.values())
    kept_txns, kept_findings = _filter_duplicate_transactions(
        parsed["txns"], parsed["findings"], existing, state.result
    )
    if state.result.duplicate_rows:
        prepared.warnings["W-DUPLICATE-ROWS"] += state.result.duplicate_rows
    if (
        overlapping
        and not state.result.duplicate_rows
        and prepared.settings.security["require_enrolled_account"]
    ):
        raise BseError(
            "E-BANK-HISTORY",
            "the file covers dates already loaded but contains none of them",
        )
    if not kept_txns:
        finish("DUPLICATE", event="RUN_DUPLICATE")
        if not prepared.defer_file_routing:
            _after_success(state.path, prepared.settings, prepared.run_id)
        return
    _persist_statement(prepared, parsed, kept_txns, kept_findings, state)
    finish("COMPLETED", event="RUN_COMPLETED")
    if not prepared.defer_file_routing:
        _after_success(state.path, prepared.settings, prepared.run_id)


def _parse_statement(prepared: _ExtractPreparation, file_arg: str, state: _ExtractState) -> dict:
    """Read, validate, and anonymize all statement fields needed for persistence."""
    header = _parse_statement_file(prepared, file_arg, state)
    identity = _parse_statement_identity(prepared, header, state)
    texts, header_findings, txns, findings = _parse_statement_texts(
        prepared, header["table"], header["fields"], header["source"]
    )
    state.result.pii_findings = sum(len(value) for value in findings) + len(header_findings)
    return {
        **header,
        **identity,
        "texts": texts,
        "header_findings": header_findings,
        "txns": txns,
        "findings": findings,
    }


def _parse_statement_file(
    prepared: _ExtractPreparation, file_arg: str, state: _ExtractState
) -> dict:
    """Locate and parse the statement header and transaction table."""
    state.path = locate(file_arg, Path(prepared.settings.files["inbox"]))
    check_file(state.path, prepared.settings.limits)
    state.sha = sha256_file(state.path)
    state.file_name = prepared.scanner.scan(state.path.name).text
    rows = read_rows(state.path, prepared.settings.limits, prepared.ctx.profile.header_row)
    state.result.period_from, state.result.period_to = _find_period(
        rows, prepared.ctx.profile, prepared.ctx.locale
    )
    verify_headings(rows, prepared.ctx)
    fields, unknown = extract_header_block(rows, prepared.ctx.profile)
    prepared.warnings["W-LAYOUT-UNKNOWN-LABEL"] += unknown
    check_currency(fields["currency_code"], prepared.ctx.currency.code)
    table, numeric_cells = parse_table(
        rows, prepared.ctx, prepared.settings.limits["max_description_chars"]
    )
    state.result.rows_read = len(table)
    prepared.warnings["W-PARSE-NUMERIC-CELL"] += numeric_cells
    exponent, locale = prepared.ctx.currency.exponent, prepared.ctx.locale
    balances = {
        "ledger_balance": parse_money(
            fields["ledger_balance"], exponent, locale, field="ledger_balance"
        )
    }
    for name in MONEY_FIELDS:
        balances[name] = parse_money(fields.get(name), exponent, locale, optional=True, field=name)
    period_from, period_to = parse_period(
        fields["period_text"], prepared.ctx.profile.period_regex, locale
    )
    queried = fields.get("queried_at")
    queried_at = parse_local_datetime(queried, locale) if queried not in (None, "") else None
    return {
        "fields": fields,
        "table": table,
        "balances": balances,
        "period_from": period_from,
        "period_to": period_to,
        "queried_at": queried_at,
        "source": prepared.source,
    }


def _parse_statement_identity(
    prepared: _ExtractPreparation, header: dict, state: _ExtractState
) -> dict:
    """Validate and anonymize the statement holder and account identity."""
    fields = header["fields"]
    holder = str(fields["holder_name"]).strip()
    account = _ident(fields["account_number"])
    if not holder or not account:
        raise BseError("E-LAYOUT-MISSING-LABEL", "holder name or account number is empty")
    account_hash = prepared.hasher.hash_field("account_number", account)
    if prepared.expected_account and account_hash != prepared.expected_account:
        raise BseError("E-BANK-MISMATCH", "this is not the account whose folder the file is in")
    holder_hash = prepared.hasher.hash_field("holder_name", holder)
    prepared.scanner.add_seed_name(holder)
    prepared.scanner.add_seed_account(account)
    state.file_name = prepared.scanner.scan(state.path.name).text
    return {"account_hash": account_hash, "holder_hash": holder_hash}


def _validate_statement(prepared: _ExtractPreparation, parsed: dict) -> None:
    """Apply reconciliation and period-policy checks to parsed transactions."""
    mode = prepared.settings.validation["reconcile"]
    if mode != "off":
        bad = reconcile(parsed["table"], prepared.ctx.profile.row_order)
        if bad and mode == "reject":
            raise BseError("E-RECON", f"{bad} rows do not follow the running balance")
        prepared.warnings["W-RECON-MISMATCH"] += bad
    mode = prepared.settings.validation["period"]
    if mode != "off":
        out = outside_period(parsed["table"], parsed["period_from"], parsed["period_to"])
        if out and mode == "reject":
            raise BseError("E-PERIOD", f"{out} rows are outside the statement period")
        prepared.warnings["W-PERIOD-OUTSIDE"] += out


def _parse_statement_texts(prepared: _ExtractPreparation, table, fields, source: str) -> tuple:
    """Scrub statement text and build transaction records and PII findings."""
    texts = {}
    header_findings: list[tuple[str, Finding]] = []
    for name in ("branch_name", "product_name"):
        raw = fields.get(name)
        if raw in (None, ""):
            texts[name] = None
            continue
        result = prepared.scanner.scan(str(raw).strip())
        texts[name] = result.text
        header_findings += [(name, finding) for finding in result.findings]
    txns, findings = [], []
    for transaction in table:
        result = prepared.scanner.scan(transaction.description, force_redact=True)
        txns.append(
            {
                "row_no": transaction.row_no,
                "movement_date": transaction.movement_date.isoformat(),
                "value_date": transaction.value_date.isoformat(),
                "description": result.text,
                "amount_minor": transaction.amount_minor,
                "ledger_balance_minor": transaction.ledger_balance_minor,
                "pii_flag": 1 if result.findings else 0,
                "source": source,
                "row_fingerprint": prepared.hasher.fingerprint(
                    [
                        transaction.movement_date.isoformat(),
                        transaction.value_date.isoformat(),
                        result.text,
                        transaction.amount_minor,
                        transaction.ledger_balance_minor,
                    ]
                ),
            }
        )
        findings.append(result.findings)
    return texts, header_findings, txns, findings


def _existing_transaction_keys(prepared: _ExtractPreparation, parsed: dict) -> Counter:
    """Count existing transaction keys that may overlap the statement."""

    def iso_date(value):
        return value.isoformat() if hasattr(value, "isoformat") else str(value)

    return Counter(
        (iso_date(movement), iso_date(value), description, amount)
        for movement, value, description, amount, stored in prepared.repo.transaction_keys(
            parsed["account_hash"],
            parsed["period_from"].isoformat(),
            parsed["period_to"].isoformat(),
            prepared.ctx.currency.code,
        )
        if stored in (None, parsed["source"])
    )


def _filter_duplicate_transactions(
    txns: list, findings: list, existing: Counter, result: RunResult
) -> tuple:
    """Remove transactions already loaded and retain their PII findings."""
    kept_txns, kept_findings = [], []
    for txn, finding in zip(txns, findings, strict=False):
        key = (
            txn["movement_date"],
            txn["value_date"],
            txn["description"],
            txn["amount_minor"],
        )
        if existing[key]:
            existing[key] -= 1
            result.duplicate_rows += 1
            result.duplicate_row_numbers.append(txn["row_no"])
        else:
            kept_txns.append(txn)
            kept_findings.append(finding)
    return kept_txns, kept_findings


def _persist_statement(
    prepared: _ExtractPreparation,
    parsed: dict,
    txns: list,
    findings: list,
    state: _ExtractState,
) -> None:
    """Persist one validated statement and its transactions atomically."""
    statement_id = str(uuid.uuid4())
    backup_database(prepared.settings.database, "load")
    prepared.repo.begin()
    try:
        prepared.repo.upsert_heading_map(
            prepared.ctx.profile.profile_id, prepared.ctx.profile.columns
        )
        prepared.repo.insert_statement(
            {
                "statement_id": statement_id,
                "run_id": prepared.run_id,
                "region_code": prepared.ctx.region_code,
                "currency_code": prepared.ctx.currency.code,
                "account_hash": parsed["account_hash"],
                "holder_hash": parsed["holder_hash"],
                "hmac_key_id": prepared.hasher.key_id,
                "branch_name": parsed["texts"]["branch_name"],
                "product_name": parsed["texts"]["product_name"],
                "period_from": parsed["period_from"].isoformat(),
                "period_to": parsed["period_to"].isoformat(),
                "queried_at": parsed["queried_at"],
                "source_timezone": prepared.ctx.locale.timezone,
                "ledger_balance_minor": parsed["balances"]["ledger_balance"],
                "overdraft_limit_minor": parsed["balances"]["overdraft_limit"],
                "unavailable_balance_minor": parsed["balances"]["unavailable_balance"],
                "reserved_balance_minor": parsed["balances"]["reserved_balance"],
                "authorised_balance_minor": parsed["balances"]["authorised_balance"],
                "available_balance_minor": parsed["balances"]["available_balance"],
            }
        )
        for name, finding in parsed["header_findings"]:
            _insert_finding(prepared.repo, statement_id, None, name, finding)
        for txn, transaction_findings in zip(txns, findings, strict=False):
            transaction_id = prepared.repo.insert_transaction({**txn, "statement_id": statement_id})
            for finding in transaction_findings:
                _insert_finding(prepared.repo, statement_id, transaction_id, "description", finding)
        prepared.repo.commit()
    except BaseException:
        prepared.repo.rollback()
        raise
    state.result.rows_loaded = len(txns)


def _insert_finding(repo, statement_id: str, transaction_id, field_name: str, f: Finding) -> None:
    repo.insert_finding(
        {
            "statement_id": statement_id,
            "transaction_id": transaction_id,
            "field_name": field_name,
            "rule_id": f.rule_id,
            "rule_source": f.source,
            "category": f.category,
            "span_start": f.start,
            "span_end": f.end,
            "action": f.action,
            "token": f.token,
        }
    )
