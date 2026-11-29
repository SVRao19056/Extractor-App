"""M9: command-line interface. No command takes a secret as an argument (LLD section 9)."""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import secrets
import sys
import uuid
from pathlib import Path

from . import __version__, logs
from .audit import AuditLogger, current_actor
from .context import build_context
from .errors import BseError
from .persistence import open_repository
from .pipeline import run_extract
from .privacy.rules import builtin_rules, region_rules, user_rules
from .settings import load_keys, load_settings
from .watcher import watch_inbox

_SAFE = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")


def _report(exc: BseError) -> None:
    print(f"status=REJECTED code={exc.code}" + (f" detail={exc.detail}" if exc.detail else ""), file=sys.stderr)


def _best_effort_audit(settings, exc: BseError) -> None:
    """Context-stage failures are audited when the database and keys are usable."""
    try:
        keys = load_keys()
        repo = open_repository(settings.database)
        try:
            repo.check_schema()
            src = settings.source
            detail = {"env": settings.env, "code": exc.code, "status": "REJECTED"}
            for k, name in (("region", "region"), ("currency", "currency"), ("profile_id", "profile")):
                v = src.get(name)
                if isinstance(v, str) and _SAFE.match(v):
                    detail[k] = v
            AuditLogger(repo, keys.audit_key, current_actor()).event("RUN_REJECTED", str(uuid.uuid4()), detail)
        finally:
            repo.close()
    except Exception:  # noqa: BLE001
        pass


def _load(args):
    settings = load_settings(env=args.env, user_path=args.user_settings)
    logs.configure(settings.logging["level"])
    return settings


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
        result = run_extract(settings, ctx, args.file, dry_run=args.dry_run)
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
        watch_inbox(settings, ctx, poll_seconds=args.poll_seconds)
    except KeyboardInterrupt:
        print("watcher stopped")
        return 0
    except BseError as exc:
        _report(exc)
        return exc.exit_code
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
    print(f"settings OK env={settings.env} region={ctx.region_code} currency={ctx.currency.code} "
          f"exponent={ctx.currency.exponent} profile={ctx.profile.profile_id} rules={len(rules)} "
          f"user_rules={len(urules)} watcher_poll_seconds={settings.watcher['poll_seconds']} "
          f"warnings={','.join(settings.warnings + ctx.warnings) or 'none'}")
    return 0


def cmd_settings_show(args) -> int:
    try:
        settings = _load(args)
        ctx = build_context(settings)
    except BseError as exc:
        _report(exc)
        return exc.exit_code
    out = settings.public_dict()
    out["context"] = {"region": ctx.region_code, "currency": ctx.currency.code, "exponent": ctx.currency.exponent,
                      "profile": ctx.profile.profile_id, "profile_version": ctx.profile.version,
                      "locale": ctx.locale.language, "timezone": ctx.locale.timezone}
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


def cmd_keys_init(args) -> int:
    if args.env != "dev":
        print("status=REJECTED code=E-CFG-NOT-ALLOWED detail=keys for this environment come from the secret store",
              file=sys.stderr)
        return 2
    kdir = Path(os.path.expanduser(os.environ.get("BSE_KEY_DIR", "~/.config/bse")))
    kdir.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = kdir / "dev.env"
    if target.exists() and not args.force:
        print("status=REJECTED code=E-CFG-NOT-ALLOWED detail=key file exists (use --force to replace)", file=sys.stderr)
        return 2
    b64 = lambda: base64.urlsafe_b64encode(secrets.token_bytes(32)).decode().rstrip("=")  # noqa: E731
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    fd = os.open(target, flags, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(f"export BSE_HMAC_KEY_ID=k{secrets.token_hex(3)}\nexport BSE_HMAC_KEY={b64()}\n"
                 f"export BSE_AUDIT_KEY={b64()}\nexport BSE_ENV=dev\n")
    os.chmod(target, 0o600)
    print(f"dev key file written: {target} (mode 600). Load it with: source {target}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="bse", description="Bank statement Extract agent")
    p.add_argument("--version", action="version", version=f"bse {__version__}")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--env", choices=["dev", "test", "staging", "prod"], help="environment (or BSE_ENV)")
    common.add_argument("--user-settings", help="path to user_settings.toml (or BSE_USER_SETTINGS)")
    sub = p.add_subparsers(dest="cmd", required=True)

    e = sub.add_parser("extract", parents=[common], help="extract one statement workbook from the inbox")
    e.add_argument("file")
    e.add_argument("--dry-run", action="store_true")
    e.set_defaults(fn=cmd_extract)

    w = sub.add_parser("watch", parents=[common], help="watch the inbox and process stable workbooks")
    w.add_argument("--poll-seconds", type=int, help="override watcher.poll_seconds for this run")
    w.set_defaults(fn=cmd_watch)

    s = sub.add_parser("settings", help="inspect settings")
    ss = s.add_subparsers(dest="sub", required=True)
    ss.add_parser("validate", parents=[common]).set_defaults(fn=cmd_settings_validate)
    ss.add_parser("show", parents=[common]).set_defaults(fn=cmd_settings_show)

    a = sub.add_parser("audit", help="audit chain")
    aa = a.add_subparsers(dest="sub", required=True)
    aa.add_parser("verify", parents=[common]).set_defaults(fn=cmd_audit_verify)

    d = sub.add_parser("db", help="database")
    dd = d.add_subparsers(dest="sub", required=True)
    dd.add_parser("migrate", parents=[common]).set_defaults(fn=cmd_db_migrate)

    k = sub.add_parser("keys", help="development keys")
    kk = k.add_subparsers(dest="sub", required=True)
    ki = kk.add_parser("init")
    ki.add_argument("--env", default="dev")
    ki.add_argument("--force", action="store_true")
    ki.set_defaults(fn=cmd_keys_init)

    args = p.parse_args(argv)
    try:
        return args.fn(args)
    except BseError as exc:
        _report(exc)
        return exc.exit_code
    except Exception as exc:  # noqa: BLE001 - type only: messages can echo data
        print(f"status=FAILED code=E-INTERNAL detail={type(exc).__name__}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
