"""Command-line interface.

File: application/src/bse/cli.py
Module: bse.cli
Purpose: Build and dispatch Bank statement Extract commands.
Inputs: Command-line arguments and application settings.
Outputs: Exit codes and command output.
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import json
import os
import re
import secrets
import shutil
import sys
import uuid
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from . import __version__, categories, history, logs, mapping
from . import budget as budget_model
from .audit import AuditLogger, current_actor
from .backup import backup_database
from .bank import ask_bank, fill_source, resolve_bank, source_hash, unsourced
from .budget import _add_masters, import_workbook
from .budget_updates import apply_workbook, write_template
from .configfile import parse_config, toml_to_yaml
from .context import build_context
from .errors import BseError
from .mapping import build_scanner, import_bank_mapping, import_corrections, seed_from_workbook
from .onboarding import accounts, onboard
from .persistence import open_repository
from .persistence.sqlite import SqliteRepository
from .pipeline import run_extract
from .privacy.hasher import PiiHasher
from .privacy.rules import builtin_rules, region_rules, user_rules
from .report_check import check_report
from .report_naming import next_report_path
from .report_scope import scoped_database
from .report_workbook import create_verified_report
from .settings import load_keys, load_settings
from .watcher import watch_inbox

_SAFE = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")
ACCOUNT_HASH_PREVIEW_LENGTH = 12  # Shortens account hashes only for human-readable CLI output.
ACCOUNT_DELETE_PREFIX_LENGTH = 8  # Requires a sufficiently specific account prefix before deletion.
REPORT_DATE_PAIR_SIZE = 2  # A report range requires exactly one start and one end date.


def _report(exc: BseError) -> None:
    print(
        f"status=REJECTED code={exc.code}" + (f" detail={exc.detail}" if exc.detail else ""),
        file=sys.stderr,
    )


def _best_effort_audit(settings, exc: BseError) -> None:
    """Context-stage failures are audited when the database and keys are usable."""
    try:
        keys = load_keys()
        repo = open_repository(settings.database)
        try:
            repo.check_schema()
            src = settings.source
            detail = {"env": settings.env, "code": exc.code, "status": "REJECTED"}
            for k, name in (
                ("region", "region"),
                ("currency", "currency"),
                ("profile_id", "profile"),
            ):
                v = src.get(name)
                if isinstance(v, str) and _SAFE.match(v):
                    detail[k] = v
            AuditLogger(repo, keys.audit_key, current_actor()).event(
                "RUN_REJECTED", str(uuid.uuid4()), detail
            )
        finally:
            repo.close()
    except Exception:  # noqa: BLE001
        pass


def _load(args):
    settings = load_settings(env=args.env, user_path=args.user_settings)
    logs.configure(settings.logging["level"])
    return settings


def _interactive() -> bool:
    return sys.stdin is not None and sys.stdin.isatty()


def _folder_bank(settings, file_arg: str) -> str | None:
    """The configured bank whose inbox folder (or account folder within it) holds the file, if any."""
    folder = Path(file_arg).parent
    for part in (folder.name, folder.parent.name):
        found = next(
            (n for n in getattr(settings, "banks", ()) if n.casefold() == part.casefold()), None
        )
        if found:
            return found
    return None


def _bank_enrol(settings, args):
    bank = args.bank or _folder_bank(settings, args.file)
    if bank is None and _interactive():
        bank = ask_bank(settings.banks, Path(args.file).name)
    result = run_extract(
        settings,
        build_context(settings),
        args.file,
        bank=bank,
        enrol_account=True,
        defer_file_routing=True,
    )
    if result.status != "DRY_RUN":
        print(result.summary())
        return result.exit_code
    print("account registered for this bank; now load the statement with 'bse extract'")
    return 0


def _bank_onboard(settings, args):
    bank = args.bank or _folder_bank(settings, args.file)
    if bank is None and _interactive():
        bank = ask_bank(settings.banks, Path(args.file).name)
    name = resolve_bank(settings.banks, bank)
    details = {
        k: getattr(args, k) or (input(f"{k} for this bank: ").strip() if _interactive() else "")
        for k in ("region", "currency", "profile")
    }
    if not all(details.values()):
        raise BseError("E-CFG-MISSING", "give --region, --currency and --profile")
    details.update(
        region=details["region"].upper(), currency=details["currency"].upper(), overrides={}
    )
    result = onboard(settings, name, details, args.file, label=args.account)
    if result.status != "DRY_RUN":
        print(result.summary())
        return result.exit_code
    print(
        f"bank onboarded: account '{args.account}' {details['region']} {details['currency']} "
        f"{details['profile']}; load its statements from the folder '{name}/{args.account}'"
    )
    return 0


def _bank_repository_action(settings, args, hasher, names) -> int:
    repo = open_repository(settings.database)
    try:
        if args.bank_action in ("mapping-import", "mapping-list"):
            source = source_hash(hasher, resolve_bank(settings.banks, args.bank))
            if args.bank_action == "mapping-list":
                for row in repo._execute(
                    "SELECT description,vendor_name,category FROM bank_vendor_map "
                    f"WHERE source={repo.ph} ORDER BY match_key",
                    (source,),
                ):
                    print(" | ".join(row))
                return 0
            if not accounts(repo, source):
                raise BseError("E-BANK-SETTINGS", "onboard the bank first")
            added = import_bank_mapping(
                repo,
                source,
                Path(args.file).expanduser(),
                build_scanner(settings, build_context(settings)),
            )
            print(f"mappings saved={added}")
            return 0
        if args.bank_action == "list":
            for source, label, region, currency, profile in repo._execute(
                "SELECT source,label,region,currency,profile FROM bank_account_profile ORDER BY source,label"
            ):
                print(
                    f"{names.get(source, 'unknown bank')} / {label}  {region} {currency} {profile}"
                )
        for source, account, when in repo._execute(
            "SELECT source,account_hash,enrolled_at FROM bank_account ORDER BY enrolled_at"
        ):
            if args.bank_action == "list":
                print(
                    f"{names.get(source, 'unknown bank')}  account "
                    f"{account[:ACCOUNT_HASH_PREVIEW_LENGTH]}  registered {when[:10]}"
                )
            elif (
                account.startswith(args.account)
                and len(args.account) >= ACCOUNT_DELETE_PREFIX_LENGTH
            ):
                repo._execute(f"DELETE FROM bank_account WHERE account_hash={repo.ph}", (account,))
                repo._execute(
                    f"DELETE FROM bank_account_profile WHERE account_hash={repo.ph}", (account,)
                )
                print("registration removed (accounts with loaded statements stay known)")
    finally:
        repo.close()
    return 0


def cmd_bank(args) -> int:
    try:
        settings = _load(args)
        if args.bank_action == "enrol":
            return _bank_enrol(settings, args)
        if args.bank_action == "onboard":
            return _bank_onboard(settings, args)
        keys = load_keys()
        hasher = PiiHasher(keys.hmac_key, keys.hmac_key_id)
        names = {source_hash(hasher, name): name for name in settings.banks}
        return _bank_repository_action(settings, args, hasher, names)
    except BseError as exc:
        _report(exc)
        return exc.exit_code


def cmd_extract(args) -> int:
    try:
        settings = _load(args)
    except BseError as exc:
        _report(exc)
        return exc.exit_code
    try:
        ctx = build_context(settings)
    except BseError as exc:
        _best_effort_audit(settings, exc)
        _report(exc)
        return exc.exit_code
    try:
        bank = getattr(args, "bank", None)
        folder = _folder_bank(settings, args.file)
        if folder:
            if bank is not None and resolve_bank(settings.banks, bank) != folder:
                raise BseError("E-CFG-BANK", "--bank differs from the folder the file is in")
            bank = folder
        if bank is None and hasattr(args, "bank") and _interactive():
            bank = ask_bank(settings.banks, Path(args.file).name)
        result = run_extract(settings, ctx, args.file, dry_run=args.dry_run, bank=bank)
    except BseError as exc:
        _report(exc)
        return exc.exit_code
    print(result.summary())
    return result.exit_code


def cmd_watch(args) -> int:
    try:
        settings = _load(args)
        load_keys()
        ctx = build_context(settings)
        user_rules(settings.user_rules_file)
        repo = open_repository(settings.database)
        try:
            repo.check_schema()
        finally:
            repo.close()
        bank = getattr(args, "bank", None)
        watch_inbox(settings, ctx, poll_seconds=args.poll_seconds, bank=bank)
    except KeyboardInterrupt:
        print("watcher stopped")
        return 0
    except BseError as exc:
        _report(exc)
        return exc.exit_code
    return 0


def cmd_settings_convert(args) -> int:
    source = Path(args.user_settings or "~/.config/bse/user_settings.toml").expanduser()
    try:
        data = parse_config(source)
        rules = data.get("pii", {}).get("rules_file")
        if rules and Path(rules).suffix == ".toml":
            old = Path(rules).expanduser()
            new = old.with_suffix(".yaml")
            if old.is_file():
                print(f"written: {toml_to_yaml(old, new)}")
                data["pii"]["rules_file"] = str(Path(rules).with_suffix(".yaml").as_posix())
        print(
            f"written: {toml_to_yaml(source, source.with_suffix('.yaml'), {'pii': data['pii']} if 'pii' in data else None)}"
        )
    except (OSError, ValueError) as exc:
        print(f"status=REJECTED detail=could not convert ({type(exc).__name__})", file=sys.stderr)
        return 2
    print("originals kept; the .yaml files are now used (comments are not carried over)")
    return 0


def cmd_settings_validate(args) -> int:
    try:
        settings = _load(args)
        ctx = build_context(settings)
        rules = builtin_rules() + region_rules(ctx.region_pack.rules)
        urules = user_rules(settings.user_rules_file)
    except BseError as exc:
        _report(exc)
        return exc.exit_code
    print(
        f"settings OK env={settings.env} region={ctx.region_code} currency={ctx.currency.code} "
        f"exponent={ctx.currency.exponent} profile={ctx.profile.profile_id} rules={len(rules)} "
        f"user_rules={len(urules)} watcher_poll_seconds={settings.watcher['poll_seconds']} "
        f"warnings={','.join(settings.warnings + ctx.warnings) or 'none'}"
    )
    return 0


def cmd_settings_show(args) -> int:
    try:
        settings = _load(args)
        ctx = build_context(settings)
    except BseError as exc:
        _report(exc)
        return exc.exit_code
    out = settings.public_dict()
    out["context"] = {
        "region": ctx.region_code,
        "currency": ctx.currency.code,
        "exponent": ctx.currency.exponent,
        "profile": ctx.profile.profile_id,
        "profile_version": ctx.profile.version,
        "locale": ctx.locale.language,
        "timezone": ctx.locale.timezone,
    }
    print(json.dumps(out, indent=2, sort_keys=True, default=str))
    return 0


def cmd_audit_verify(args) -> int:
    try:
        settings = _load(args)
        keys = load_keys()
        repo = open_repository(settings.database)
        try:
            repo.check_schema()
            broken, count = AuditLogger(repo, keys.audit_key).verify_chain()
        finally:
            repo.close()
    except BseError as exc:
        _report(exc)
        return exc.exit_code
    if broken:
        print(f"audit chain BROKEN at seq={broken} events={count}", file=sys.stderr)
        return 5
    print(f"audit chain OK events={count}")
    return 0


def cmd_db_migrate(args) -> int:
    try:
        settings = _load(args)
        env = dict(os.environ)
        cfg = dict(settings.database)
        if cfg["driver"] == "postgres" and env.get("BSE_DB_MIGRATOR_USER"):
            cfg["user"] = env["BSE_DB_MIGRATOR_USER"]
            env["BSE_DB_PASSWORD"] = env.get("BSE_DB_MIGRATOR_PASSWORD", "")
        repo = open_repository(cfg, env)
        try:
            applied = repo.migrate()
        finally:
            repo.close()
    except BseError as exc:
        _report(exc)
        return exc.exit_code
    print(f"migrations applied: {', '.join(applied) if applied else 'none (up to date)'}")
    return 0


def cmd_db_backfill_source(args) -> int:
    """Set the source on rows loaded before the column existed. Rows that have one are left alone."""
    try:
        settings = _load(args)
        keys = load_keys()
        name = resolve_bank(settings.banks, args.bank)
        env = dict(os.environ)
        cfg = dict(settings.database)
        if cfg["driver"] == "postgres" and env.get("BSE_DB_MIGRATOR_USER"):
            cfg["user"] = env["BSE_DB_MIGRATOR_USER"]
            env["BSE_DB_PASSWORD"] = env.get("BSE_DB_MIGRATOR_PASSWORD", "")
        repo = open_repository(cfg, env)
        try:
            repo.check_schema()
            value = source_hash(PiiHasher(keys.hmac_key, keys.hmac_key_id), name)
            count = repo._execute(
                "SELECT COUNT(*) FROM statement_transaction WHERE source IS NULL"
            )[0][0]
            repo._execute(
                f"UPDATE statement_transaction SET source={repo.ph} WHERE source IS NULL", (value,)
            )
        finally:
            repo.close()
    except BseError as exc:
        _report(exc)
        return exc.exit_code
    print(f"source set on {count} transactions")
    return 0


def _bank_names(settings) -> dict:
    """hash -> configured name, so the report can show the bank. Empty when keys are not loaded."""
    try:
        keys = load_keys()
    except BseError:
        return {}
    hasher = PiiHasher(keys.hmac_key, keys.hmac_key_id)
    return {source_hash(hasher, name): name for name in settings.banks}


def _apply_default_source(settings) -> None:
    """With exactly one configured bank, it is the source of every transaction that has none."""
    repo = open_repository(settings.database)
    try:
        try:
            missing = unsourced(repo)
        except BseError:  # not migrated yet: nothing to fill
            return
        if not missing:
            return
        if len(settings.banks) != 1:
            print(
                f"warning: {missing} transactions have no source; set one name under [banks] in user settings, "
                "or run 'bse db backfill-source --bank <name>'"
            )
            return
        try:
            keys = load_keys()
        except BseError:
            print(f"warning: keys not loaded; {missing} transactions still have no source")
            return
        copy = backup_database(settings.database, "source")
        if copy:
            print(f"database backup: {copy}")
        hasher = PiiHasher(keys.hmac_key, keys.hmac_key_id)
        fill_source(repo, source_hash(hasher, resolve_bank(settings.banks)))
        print(f"default source set on {missing} transactions")
    finally:
        repo.close()


def cmd_report_place(args) -> int:
    try:
        settings = _load(args)
        source = Path(args.file).expanduser().resolve()
        if not source.is_file():
            raise BseError("E-FILE-FORMAT", "report source file not found")
        directory = Path(settings.reports["directory"]) / settings.reports["folder"]
        target = next_report_path(directory, date.today())
        shutil.copy2(source, target)
        print(f"report placed: {target}")
        return 0
    except BseError as exc:
        _report(exc)
        return exc.exit_code
    except OSError:
        print("status=FAILED code=E-FILE-FORMAT detail=cannot place report", file=sys.stderr)
        return 3


def statement_range(database: Path) -> tuple:
    """(count, first date, last date) of the loaded bank transactions."""
    repo = SqliteRepository(str(database))
    repo.connect()
    try:
        repo.check_schema()
        return tuple(
            repo._execute(
                "SELECT COUNT(*),MIN(movement_date),MAX(movement_date) FROM statement_transaction"
            )[0]
        )
    finally:
        repo.close()


@contextlib.contextmanager
def _report_scope(settings, args, database):
    """The database to report from: one bank if asked, and only one currency."""
    source = None
    bank = getattr(args, "bank", None)
    if bank:
        keys = load_keys()
        source = source_hash(
            PiiHasher(keys.hmac_key, keys.hmac_key_id), resolve_bank(settings.banks, bank)
        )
    default = (getattr(settings, "source", None) or {}).get("currency", "")
    wanted = (getattr(args, "currency", None) or "").upper() or None
    with scoped_database(Path(database), default, source, wanted) as (path, left_out, currency):
        if left_out:
            print(
                f"note: {left_out} transactions of other banks or currencies are not in this report ({currency})"
            )
        if default and currency != default:
            print(
                f"warning: the budget is in {default}; budget comparisons in this {currency} report are not valid"
            )
        yield path


def cmd_report_verify(args) -> int:
    try:
        results = check_report(Path(args.file).expanduser(), args.all_transactions)
    except BseError as exc:
        _report(exc)
        return exc.exit_code
    for name, passed, detail in results:
        print(f"{'SKIP' if passed is None else 'PASS' if passed else 'FAIL'}  {name} - {detail}")
    failed = sum(passed is False for _, passed, _ in results)
    print(f"{failed} check(s) failed" if failed else "all checks passed")
    return 1 if failed else 0


def cmd_report_generate(args) -> int:
    try:
        settings = _load(args)
        template = Path(args.template).expanduser().resolve()
        if not template.is_file():
            raise BseError("E-FILE-FORMAT", "report template file not found")
        database = Path(settings.database["path"]).expanduser()
        directory = Path(settings.reports["directory"]) / settings.reports["folder"]
        target = next_report_path(directory, date.today())
        entered = [date.fromisoformat(v) for v in (args.date_from, args.date_to) if v]
        if len(entered) == REPORT_DATE_PAIR_SIZE and entered[0] > entered[1]:
            raise BseError("E-CFG-NOT-ALLOWED", "--from is after --to")
        unmatched = target.with_name(f"{target.stem}-unmatched.xlsx")
        unmatched.unlink(missing_ok=True)
        count, first, last = statement_range(database)
        if not count:
            print(
                f"status=REJECTED detail=no bank transactions in {database}: load a statement first "
                "with 'bse extract <file in inbox>'",
                file=sys.stderr,
            )
            return 3
        print(f"transactions: {count} from {first} to {last} in {database}")
        _apply_default_source(settings)
        with _report_scope(settings, args, database) as scoped:
            target, results = create_verified_report(
                scoped,
                template,
                target,
                args.date_from,
                args.date_to,
                unmatched,
                args.plan,
                sources=_bank_names(settings),
                current_budget=getattr(args, "budget", "as-of") == "current",
            )
        failures = [(name, detail) for name, passed, detail in results if passed is False]
        if failures:
            for name, detail in failures:
                print(f"FAIL  {name} - {detail}", file=sys.stderr)
            print(
                f"status=FAILED detail=totals did not reconcile; do not use {target}",
                file=sys.stderr,
            )
            return 1
        print(f"verification: {sum(passed is True for _, passed, _ in results)} checks passed")
        print(f"report generated: {target}")
        if unmatched.exists():
            print(f"unmatched items: {unmatched}")
        return 0
    except BseError as exc:
        _report(exc)
        return exc.exit_code
    except (OSError, ValueError) as exc:
        print(f"status=FAILED code=E-FILE-FORMAT detail={type(exc).__name__}", file=sys.stderr)
        return 3


def cmd_mapping(args) -> int:
    try:
        settings, ctx, repo = _budget_context(args)
        try:
            scanner = build_scanner(settings, ctx)
            action = seed_from_workbook if args.sub == "seed" else import_corrections
            counts = action(repo, Path(args.file).expanduser(), scanner)
            print(" ".join(f"{k}={v}" for k, v in counts.items()))
            return 0
        finally:
            repo.close()
    except BseError as exc:
        _report(exc)
        return exc.exit_code


def cmd_exclude(args) -> int:
    try:
        _, _, repo = _budget_context(args)
        try:
            repo._execute(repo._ignore_insert("share_exclusion", ("category",)), (args.category,))
            print("excluded from the shared total")
            return 0
        finally:
            repo.close()
    except BseError as exc:
        _report(exc)
        return exc.exit_code


def cmd_category(args) -> int:
    try:
        _, _, repo = _budget_context(args)
        try:
            action = args.category_action
            if action == "list":
                for node in categories.tree(repo):
                    print("  " * node["depth"] + node["name"])
                return 0
            if action == "add":
                categories.add(repo, args.name, args.parent, args.position)
            elif action == "rename":
                categories.rename(repo, args.name, args.to)
            elif action == "move":
                categories.move(
                    repo, args.name, args.parent, to_top=args.top, position=args.position
                )
            else:
                categories.delete(repo, args.name, args.move_to)
            print("done: run 'report generate' to refresh the spreadsheet")
            return 0
        finally:
            repo.close()
    except BseError as exc:
        _report(exc)
        return exc.exit_code


def _add_category_commands(sub, common) -> None:
    root = sub.add_parser("category", help="maintain the category tree")
    actions = root.add_subparsers(dest="category_action", required=True)
    actions.add_parser("list", parents=[common]).set_defaults(fn=cmd_category)
    for action in ("add", "rename", "move", "delete"):
        parser = actions.add_parser(action, parents=[common])
        parser.add_argument("name")
        parser.set_defaults(fn=cmd_category)
        if action in ("add", "move"):
            parser.add_argument("--parent")
            parser.add_argument("--position", type=int)
        if action == "move":
            parser.add_argument("--top", action="store_true", help="make it a major category")
        if action == "rename":
            parser.add_argument("--to", required=True)
        if action == "delete":
            parser.add_argument("--move-to")


def _with_repo(args, work) -> int:
    try:
        _, _, repo = _budget_context(args)
        try:
            work(repo)
            return 0
        finally:
            repo.close()
    except BseError as exc:
        _report(exc)
        return exc.exit_code


def cmd_rule(args) -> int:
    def work(repo):
        if args.rule_action == "list":
            for pattern, vendor, category in mapping.rules(repo):
                print(f"{pattern} -> {vendor} / {category}")
        elif args.rule_action == "set":
            mapping.set_rule(repo, args.keyword, args.merchant, args.category)
        else:
            mapping.delete_rule(repo, args.keyword)

    return _with_repo(args, work)


def cmd_share(args) -> int:
    def work(repo):
        value = None if getattr(args, "inherit", False) else getattr(args, "multiplier", None)
        if args.share_action == "item":
            budget_model.share_item(repo, args.major, args.description, value)
        elif args.share_action == "category":
            budget_model.share_category(repo, args.name, value)
        else:
            for category, description, monthly, factor in budget_model.sharing_rows(repo):
                print(f"{category} | {description} | {monthly:.2f} | x{factor:g}")

    return _with_repo(args, work)


def _add_rule_and_share_commands(sub, common) -> None:
    rule = sub.add_parser("rule", help="keyword rules for merchant and category")
    actions = rule.add_subparsers(dest="rule_action", required=True)
    for action in ("list", "set", "delete"):
        parser = actions.add_parser(action, parents=[common])
        parser.set_defaults(fn=cmd_rule)
        if action != "list":
            parser.add_argument("keyword")
        if action == "set":
            parser.add_argument("--merchant", required=True)
            parser.add_argument("--category", required=True)
    share = sub.add_parser("share", help="which budget amounts are shared")
    actions = share.add_subparsers(dest="share_action", required=True)
    actions.add_parser("list", parents=[common]).set_defaults(fn=cmd_share)
    for action, names in (("item", ("major", "description")), ("category", ("name",))):
        parser = actions.add_parser(action, parents=[common])
        parser.set_defaults(fn=cmd_share)
        for name in names:
            parser.add_argument(name)
        choice = parser.add_mutually_exclusive_group(required=True)
        choice.add_argument("--multiplier", type=float)
        choice.add_argument("--inherit", action="store_true", help="remove the setting")


def _budget_context(args):
    settings = _load(args)
    ctx = build_context(settings)
    repo = open_repository(settings.database)
    repo.connect()
    repo.check_schema()
    return settings, ctx, repo


def _minor_amount(raw: str, exponent: int) -> int:
    try:
        amount = Decimal(raw)
    except InvalidOperation:
        raise BseError("E-BUDGET-AMOUNT", "amount must be numeric") from None
    if amount < 0:
        raise BseError("E-BUDGET-AMOUNT", "amount must not be negative")
    minor = amount * (Decimal(10) ** exponent)
    if minor != minor.to_integral_value():
        raise BseError("E-BUDGET-AMOUNT", "amount exceeds currency precision")
    return int(minor)


def _budget_category(repo, major: str, minor: str) -> None:
    found = repo._execute(
        f"SELECT 1 FROM budget_category WHERE major_category={repo.ph} AND minor_category={repo.ph}",
        (major, minor),
    )
    if not found:
        raise BseError("E-BUDGET-CATEGORY", "major/minor category not found")


def _budget_item_action(args, ctx, repo) -> int:
    action = args.budget_action
    ph = repo.ph
    if action == "list":
        rows = repo._execute(
            "SELECT budget_item_id, description, major_category, minor_category, "
            "payment_frequency, amount_per_frequency_minor, currency_code, active "
            "FROM budget_item ORDER BY budget_item_id"
        )
        for row in rows:
            print("\t".join(str(value) for value in row))
        return 0
    if action == "add":
        _budget_category(repo, args.major, args.minor)
        amount = _minor_amount(args.amount, ctx.currency.exponent)
        repo._execute(
            f"INSERT INTO budget_item (description,major_category,minor_category,payment_frequency,"
            f"amount_per_frequency_minor,currency_code) VALUES ({ph},{ph},{ph},{ph},{ph},{ph})",
            (args.description, args.major, args.minor, args.frequency, amount, ctx.currency.code),
        )
        _add_masters(repo, args.description, args.major, args.minor)
        print("budget item added")
        return 0
    if action == "delete":
        repo._execute(f"DELETE FROM budget_item WHERE budget_item_id={ph}", (args.id,))
        print("budget item deleted")
        return 0
    row = repo._execute(
        f"SELECT description,major_category,minor_category,payment_frequency,"
        f"amount_per_frequency_minor,currency_code FROM budget_item WHERE budget_item_id={ph}",
        (args.id,),
    )
    if not row:
        raise BseError("E-BUDGET-NOT-FOUND", "budget item not found")
    current = list(row[0])
    description = args.description if args.description is not None else current[0]
    major = args.major if args.major is not None else current[1]
    minor = args.minor if args.minor is not None else current[2]
    frequency = args.frequency if args.frequency is not None else current[3]
    amount = (
        _minor_amount(args.amount, ctx.currency.exponent) if args.amount is not None else current[4]
    )
    _budget_category(repo, major, minor)
    repo._execute(
        f"UPDATE budget_item SET description={ph},major_category={ph},minor_category={ph},"
        f"payment_frequency={ph},amount_per_frequency_minor={ph},currency_code={ph} "
        f"WHERE budget_item_id={ph}",
        (description, major, minor, frequency, amount, ctx.currency.code, args.id),
    )
    print("budget item changed")
    return 0


def _budget_income_action(args, ctx, repo) -> int:
    action = args.budget_action
    ph = repo.ph
    if action == "list":
        rows = repo._execute(
            "SELECT budget_income_id, description, amount_minor, currency_code, active "
            "FROM budget_income ORDER BY budget_income_id"
        )
        for row in rows:
            print("\t".join(str(value) for value in row))
        return 0
    if action == "add":
        amount = _minor_amount(args.amount, ctx.currency.exponent)
        repo._execute(
            f"INSERT INTO budget_income (description,amount_minor,currency_code) VALUES ({ph},{ph},{ph})",
            (args.description, amount, ctx.currency.code),
        )
        print("budget income added")
        return 0
    if action == "delete":
        repo._execute(f"DELETE FROM budget_income WHERE budget_income_id={ph}", (args.id,))
        print("budget income deleted")
        return 0
    amount = _minor_amount(args.amount, ctx.currency.exponent) if args.amount is not None else None
    fields, params = [], []
    if args.description is not None:
        fields.append(f"description={ph}")
        params.append(args.description)
    if amount is not None:
        fields.append(f"amount_minor={ph}")
        params.append(amount)
    if not fields:
        raise BseError("E-BUDGET-NOT-FOUND", "no income changes supplied")
    repo._execute(
        f"UPDATE budget_income SET {','.join(fields)} WHERE budget_income_id={ph}",
        tuple(params) + (args.id,),
    )
    print("budget income changed")
    return 0


def _budget_file_action(args, ctx, repo) -> int:
    kind = args.budget_kind
    if kind == "import":
        counts = import_workbook(
            repo, Path(args.file).expanduser(), ctx.currency.code, args.replace
        )
    elif kind == "template":
        print(f"template written: {write_template(repo, Path(args.file).expanduser())}")
        return 0
    else:
        counts = apply_workbook(repo, Path(args.file).expanduser(), ctx.currency.code)
    print(" ".join(f"{k}={v}" for k, v in counts.items()))
    return 0


def _budget_categories_action(repo) -> int:
    rows = repo._execute(
        "SELECT major_category, minor_category, parent_major_category, payment_frequency, "
        "COALESCE(shared_budget_minor,0) "
        "FROM budget_category ORDER BY category_id"
    )
    for row in rows:
        print("\t".join("" if value is None else str(value) for value in row))
    return 0


def cmd_budget(args) -> int:
    try:
        _, ctx, repo = _budget_context(args)
        try:
            action = args.budget_action
            kind = args.budget_kind
            if kind in ("import", "template", "apply"):
                return _budget_file_action(args, ctx, repo)
            if kind == "categories" and action == "list":
                return _budget_categories_action(repo)
            if kind == "item":
                return _budget_item_action(args, ctx, repo)
            if kind == "income":
                return _budget_income_action(args, ctx, repo)
            raise BseError("E-BUDGET-ACTION", "unsupported budget operation")
        finally:
            repo.close()
    except BseError as exc:
        _report(exc)
        return exc.exit_code


def cmd_keys_init(args) -> int:
    if args.env != "dev":
        print(
            "status=REJECTED code=E-CFG-NOT-ALLOWED detail=keys for this environment come from the secret store",
            file=sys.stderr,
        )
        return 2
    kdir = Path(os.path.expanduser(os.environ.get("BSE_KEY_DIR", "~/.config/bse")))
    kdir.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = kdir / "dev.env"
    if target.exists() and not args.force:
        print(
            "status=REJECTED code=E-CFG-NOT-ALLOWED detail=key file exists (use --force to replace)",
            file=sys.stderr,
        )
        return 2
    b64 = lambda: base64.urlsafe_b64encode(secrets.token_bytes(32)).decode().rstrip("=")  # noqa: E731
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    fd = os.open(target, flags, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(
            f"export BSE_HMAC_KEY_ID=k{secrets.token_hex(3)}\nexport BSE_HMAC_KEY={b64()}\n"
            f"export BSE_AUDIT_KEY={b64()}\nexport BSE_ENV=dev\n"
        )
    os.chmod(target, 0o600)
    print(f"dev key file written: {target} (mode 600). Load it with: source {target}")
    return 0


def _change_reason(args) -> str | None:
    """A label for the backup when the command can change data or schema, else None."""
    fn = args.fn
    if fn in (cmd_db_migrate, cmd_db_backfill_source, cmd_mapping, cmd_exclude):
        return {
            cmd_db_migrate: "migrate",
            cmd_db_backfill_source: "backfill",
            cmd_mapping: "mapping",
            cmd_exclude: "exclude",
        }[fn]
    for command, attribute in (
        (cmd_category, "category_action"),
        (cmd_rule, "rule_action"),
        (cmd_share, "share_action"),
        (cmd_budget, "budget_action"),
        (cmd_budget_version, "budget_action"),
    ):
        if fn is command:
            action = getattr(args, attribute)
            return (
                None
                if action in ("list", "show", "template")
                else f"{attribute.split('_')[0]}-{action}"
            )
    if fn is cmd_bank and args.bank_action in ("remove", "onboard", "mapping-import"):
        return f"bank-{args.bank_action}"
    return None


def _record_version(settings, reason: str) -> None:
    """Keep the budget history up to date after a command that may have changed it."""
    try:
        repo = open_repository(settings.database)
        try:
            version_id = history.record(repo, reason)
        finally:
            repo.close()
    except BseError:  # for example a database that is not migrated yet
        print("warning: budget history was not updated; it will be at the next change or report")
        return
    if version_id:
        print(f"budget version: {version_id}")


def cmd_budget_version(args) -> int:
    def work(repo):
        if args.budget_action == "list":
            for v in history.versions(repo):
                start = "start" if v["effective_from"] == history.START else v["effective_from"]
                print(f"{v['version_id']}  from {start}  {v['reason']}")
        elif args.budget_action == "show":
            for change in history.changes_of(repo, args.version_id):
                name, before, after = history.describe(change)
                print(f"{change['operation']:6} {name}: {before} -> {after}")
        else:
            history.set_effective(repo, args.version_id, args.date)
            print("effective date changed")

    return _with_repo(args, work)


def cmd_db_backup(args) -> int:
    copy = backup_database(_load(args).database, args.label)
    print(f"database backup: {copy}" if copy else "no database to back up")
    return 0


def _add_extract_parser(sub, common) -> None:
    """Add statement extraction arguments to the CLI parser."""
    parser = sub.add_parser(
        "extract", parents=[common], help="extract one statement workbook from the inbox"
    )
    parser.add_argument("file")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--bank",
        help="bank the statement comes from, as named in user settings (otherwise you are asked)",
    )
    parser.set_defaults(fn=cmd_extract)


def _add_bank_parser(sub, common) -> None:
    """Add bank enrolment and account-management arguments to the CLI parser."""
    parser = sub.add_parser("bank", help="register which accounts belong to which bank")
    actions = parser.add_subparsers(dest="bank_action", required=True)
    enrol = actions.add_parser("enrol", parents=[common], help="trust the account in a statement")
    enrol.add_argument("file")
    enrol.add_argument("--bank")
    enrol.set_defaults(fn=cmd_bank)
    actions.add_parser("list", parents=[common]).set_defaults(fn=cmd_bank)
    boarding = actions.add_parser(
        "onboard", parents=[common], help="register a bank from a statement"
    )
    boarding.add_argument("file")
    for option in ("--bank", "--region", "--currency", "--profile"):
        boarding.add_argument(option)
    boarding.add_argument(
        "--account", default="main", help="your nickname for the account; also its folder"
    )
    boarding.set_defaults(fn=cmd_bank)
    for action, needs_file in (("mapping-import", True), ("mapping-list", False)):
        mapped = actions.add_parser(
            action, parents=[common], help="this bank's vendors and categories"
        )
        if needs_file:
            mapped.add_argument("file")
        mapped.add_argument("--bank", required=True)
        mapped.set_defaults(fn=cmd_bank)
    removal = actions.add_parser("remove", parents=[common])
    removal.add_argument("account", help="at least 8 characters of the hash shown by 'bank list'")
    removal.set_defaults(fn=cmd_bank)


def _add_watch_parser(sub, common) -> None:
    """Add inbox watcher arguments to the CLI parser."""
    parser = sub.add_parser(
        "watch", parents=[common], help="watch the inbox and process stable workbooks"
    )
    parser.add_argument(
        "--poll-seconds", type=int, help="override watcher.poll_seconds for this run"
    )
    parser.add_argument(
        "--bank", help="bank of statements dropped directly in the inbox, outside the bank folders"
    )
    parser.set_defaults(fn=cmd_watch)


def _add_settings_parsers(sub, common) -> None:
    """Add settings inspection arguments to the CLI parser."""
    parser = sub.add_parser("settings", help="inspect settings")
    actions = parser.add_subparsers(dest="sub", required=True)
    actions.add_parser("validate", parents=[common]).set_defaults(fn=cmd_settings_validate)
    actions.add_parser("show", parents=[common]).set_defaults(fn=cmd_settings_show)
    actions.add_parser(
        "convert", parents=[common], help="write your TOML settings as YAML, keeping the originals"
    ).set_defaults(fn=cmd_settings_convert)


def _add_audit_and_db_parsers(sub, common) -> None:
    """Add audit and database arguments to the CLI parser."""
    audit = sub.add_parser("audit", help="audit chain")
    audit_actions = audit.add_subparsers(dest="sub", required=True)
    audit_actions.add_parser("verify", parents=[common]).set_defaults(fn=cmd_audit_verify)
    database = sub.add_parser("db", help="database")
    database_actions = database.add_subparsers(dest="sub", required=True)
    database_actions.add_parser("migrate", parents=[common]).set_defaults(fn=cmd_db_migrate)
    backup = database_actions.add_parser("backup", parents=[common], help="copy the database now")
    backup.add_argument("--label", choices=("manual", "merge"), default="manual")
    backup.set_defaults(fn=cmd_db_backup)
    backfill = database_actions.add_parser("backfill-source", parents=[common])
    backfill.add_argument("--bank", required=True)
    backfill.set_defaults(fn=cmd_db_backfill_source)


def _add_report_parser(sub, common) -> None:
    """Add report placement, verification, and generation arguments."""
    parser = sub.add_parser("report", help="place generated reports")
    actions = parser.add_subparsers(dest="sub", required=True)
    place = actions.add_parser("place", parents=[common])
    place.add_argument("file")
    place.set_defaults(fn=cmd_report_place)
    verify = actions.add_parser("verify", help="check a report's totals against its transactions")
    verify.add_argument("file")
    verify.add_argument(
        "--all-transactions",
        action="store_true",
        help="the report covers every loaded transaction: also check total till date",
    )
    verify.set_defaults(fn=cmd_report_verify)
    generate = actions.add_parser("generate", parents=[common])
    generate.add_argument("--template", required=True)
    generate.add_argument("--from", dest="date_from", help="period start YYYY-MM-DD")
    generate.add_argument("--bank", help="report one bank only")
    generate.add_argument("--currency", help="report the accounts in this currency")
    generate.add_argument("--plan", help="budget plan (tab name); default is the first imported")
    generate.add_argument("--to", dest="date_to", help="period end YYYY-MM-DD")
    generate.add_argument(
        "--budget",
        choices=("as-of", "current"),
        default="as-of",
        help="for a dated report: the budget version in effect then (default), or today's",
    )
    generate.set_defaults(fn=cmd_report_generate)


def _add_mapping_parser(sub, common) -> None:
    """Add vendor/category mapping arguments to the CLI parser."""
    parser = sub.add_parser("mapping", help="maintain the vendor/category master table")
    actions = parser.add_subparsers(dest="sub", required=True)
    for name, text in (
        ("seed", "load the master from the manual workbook"),
        ("import", "apply a corrected unmatched items workbook"),
    ):
        action = actions.add_parser(name, parents=[common], help=text)
        action.add_argument("file")
        action.set_defaults(fn=cmd_mapping)
    exclude = actions.add_parser(
        "exclude", parents=[common], help="leave a category out of the shared total"
    )
    exclude.add_argument("category")
    exclude.set_defaults(fn=cmd_exclude)


def _add_budget_parser(sub, common) -> None:
    """Add personal budget arguments to the CLI parser."""
    parser = sub.add_parser(
        "budget", parents=[common], help="maintain personal budget items, income and categories"
    )
    kinds = parser.add_subparsers(dest="budget_kind", required=True)
    categories_parser = kinds.add_parser("categories", help="persisted budget categories")
    categories_actions = categories_parser.add_subparsers(dest="budget_action", required=True)
    categories_actions.add_parser("list").set_defaults(fn=cmd_budget)
    _add_budget_mutation_parser(kinds)
    _add_budget_history_parser(kinds)
    _add_budget_item_parsers(kinds)


def _add_budget_mutation_parser(kinds) -> None:
    """Add budget import, template, and apply arguments."""
    imported = kinds.add_parser(
        "import", help="replace categories and budget items from a workbook"
    )
    imported.add_argument("file")
    imported.add_argument("--replace", action="store_true", help="discard category and item edits")
    imported.set_defaults(fn=cmd_budget, budget_action="import")
    for name, text in (
        ("template", "write a budget update spreadsheet to fill in"),
        ("apply", "apply a filled budget update spreadsheet"),
    ):
        parser = kinds.add_parser(name, help=text)
        parser.add_argument("file")
        parser.set_defaults(fn=cmd_budget, budget_action=name)


def _add_budget_history_parser(kinds) -> None:
    """Add budget history arguments."""
    history_parser = kinds.add_parser("version", help="budget history").add_subparsers(
        dest="budget_action", required=True
    )
    history_parser.add_parser("list").set_defaults(fn=cmd_budget_version)
    shown = history_parser.add_parser("show")
    shown.add_argument("version_id")
    shown.set_defaults(fn=cmd_budget_version)
    effective = history_parser.add_parser(
        "effective", help="correct the date a version applies from"
    )
    effective.add_argument("version_id")
    effective.add_argument("date", help="YYYY-MM-DD")
    effective.set_defaults(fn=cmd_budget_version)


def _add_budget_item_parsers(kinds) -> None:
    """Add budget item and income arguments."""
    for kind in ("item", "income"):
        kind_parser = kinds.add_parser(kind)
        actions = kind_parser.add_subparsers(dest="budget_action", required=True)
        actions.add_parser("list").set_defaults(fn=cmd_budget)
        add = actions.add_parser("add")
        add.add_argument("--description", required=True)
        add.add_argument("--amount", required=True)
        if kind == "item":
            add.add_argument("--major", required=True)
            add.add_argument("--minor", required=True)
            add.add_argument(
                "--frequency",
                required=True,
                choices=["Monthly", "Yearly", "Bi-Yearly", "Quarterly", "Weekly"],
            )
        add.set_defaults(fn=cmd_budget)
        change = actions.add_parser("change")
        change.add_argument("id", type=int)
        change.add_argument("--description")
        change.add_argument("--amount")
        if kind == "item":
            change.add_argument("--major")
            change.add_argument("--minor")
            change.add_argument(
                "--frequency", choices=["Monthly", "Yearly", "Bi-Yearly", "Quarterly", "Weekly"]
            )
        change.set_defaults(fn=cmd_budget)
        delete = actions.add_parser("delete")
        delete.add_argument("id", type=int)
        delete.set_defaults(fn=cmd_budget)


def _add_keys_parser(sub) -> None:
    """Add development key arguments to the CLI parser."""
    parser = sub.add_parser("keys", help="development keys")
    actions = parser.add_subparsers(dest="sub", required=True)
    initialize = actions.add_parser("init")
    initialize.add_argument("--env", default="dev")
    initialize.add_argument("--force", action="store_true")
    initialize.set_defaults(fn=cmd_keys_init)


def _build_parser() -> argparse.ArgumentParser:
    """Build the complete bse command-line parser."""
    p = argparse.ArgumentParser(prog="bse", description="Bank statement Extract agent")
    p.add_argument("--version", action="version", version=f"bse {__version__}")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--env", choices=["dev", "test", "staging", "prod"], help="environment (or BSE_ENV)"
    )
    common.add_argument("--user-settings", help="path to user_settings.yaml (or BSE_USER_SETTINGS)")
    sub = p.add_subparsers(dest="cmd", required=True)
    _add_extract_parser(sub, common)
    _add_bank_parser(sub, common)
    _add_watch_parser(sub, common)
    _add_settings_parsers(sub, common)
    _add_audit_and_db_parsers(sub, common)
    _add_report_parser(sub, common)
    _add_mapping_parser(sub, common)
    _add_category_commands(sub, common)
    _add_rule_and_share_commands(sub, common)
    _add_budget_parser(sub, common)
    _add_keys_parser(sub)
    return p


def main(argv: list[str] | None = None) -> int:
    p = _build_parser()
    args = p.parse_args(argv)
    try:
        reason = _change_reason(args)
        settings = None
        if reason:
            with contextlib.suppress(BseError):
                settings = _load(args)
        if settings:
            copy = backup_database(settings.database, reason)  # a failure here stops the command
            if copy:
                print(f"database backup: {copy}")
        code = args.fn(args)
        if settings and code == 0:
            _record_version(settings, reason)
        return code
    except BseError as exc:
        _report(exc)
        return exc.exit_code
    except Exception as exc:  # noqa: BLE001 - type only: messages can echo data
        print(f"status=FAILED code=E-INTERNAL detail={type(exc).__name__}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
