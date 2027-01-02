"""Bank onboarding: a profile for every bank account, on top of the settings file.

A bank has accounts; each account has its own region, currency and statement layout, and its statements.
These are data (region packs, layout profiles), so no code is specific to a country.
"""

from __future__ import annotations

import dataclasses
import importlib
import json
from pathlib import Path

from .bank import folder_names, source_hash
from .context import build_context
from .errors import BseError
from .parsing.header_block import extract_header_block
from .persistence import open_repository
from .persistence.base import utc_now
from .privacy.hasher import PiiHasher
from .reader import check_file, locate, read_rows
from .settings import load_keys

FIELDS = ("region", "currency", "profile", "overrides")


def accounts(repo, source: str) -> list[dict]:
    """The registered accounts of one bank."""
    rows = repo._execute(
        "SELECT account_hash,label,region,currency,profile,overrides FROM bank_account_profile "
        f"WHERE source={repo.ph} ORDER BY label",
        (source,),
    )
    return [
        {
            "account_hash": a,
            "label": label,
            "region": region,
            "currency": currency,
            "profile": profile,
            "overrides": json.loads(overrides),
        }
        for a, label, region, currency, profile, overrides in rows
    ]


def _with(settings, details: dict):
    return dataclasses.replace(settings, source={k: details[k] for k in FIELDS})


def _account_of(settings, path: str, hasher) -> str | None:
    """The hashed account number the file shows when read with these settings; None if it cannot be read."""
    try:
        context = build_context(settings)
        found = locate(path, Path(settings.files["inbox"]))
        check_file(found, settings.limits)
        rows = read_rows(found, settings.limits, context.profile.header_row)
        fields, _ = extract_header_block(rows, context.profile)
        account = fields["account_number"]
        normalized_account = (
            str(int(account))
            if isinstance(account, float) and account.is_integer()
            else str(account).strip()
        )
        return hasher.hash_field("account_number", normalized_account)
    except (BseError, KeyError, OSError):
        return None  # the full checks that follow report what is wrong with the file


def settings_for_statement(settings, name: str, source: str, path: str, hasher, *args, **options):
    """(settings to read this statement with, account hash it must show or None).

    A file in '<bank>/<account label>/' must be that account. Otherwise the registered account whose number
    the file shows is used, and failing that the bank's defaults.
    """
    environ = args[0] if args else options.get("environ")
    repo = open_repository(settings.database, environ)
    try:
        try:
            known = accounts(repo, source)
        except Exception:  # noqa: BLE001 - a database that is not migrated has no profiles
            known = []
    finally:
        repo.close()
    block = settings.bank_sources.get(name)
    fallback = dataclasses.replace(settings, source=block) if block else settings
    if block and any(block["region"] != account["region"] for account in known):
        raise BseError(
            "E-BANK-SETTINGS",
            "the settings file and the bank's registration differ: onboard it again",
        )
    file = Path(path)
    if file.parent.parent.name.casefold() == name.casefold():
        account = next(
            (a for a in known if a["label"].casefold() == file.parent.name.casefold()), None
        )
        if account is None:
            return fallback, "not-registered"
        return _with(settings, account), account["account_hash"]
    for account in known:
        candidate = _with(settings, account)
        if _account_of(candidate, path, hasher) == account["account_hash"]:
            return candidate, None
    return fallback, None


def save(repo, source: str, account_hash: str, label: str, details: dict) -> None:
    ph = repo.ph
    repo._execute(
        f"DELETE FROM bank_account_profile WHERE source={ph} AND account_hash={ph}",
        (source, account_hash),
    )
    repo._execute(
        "INSERT INTO bank_account_profile (source,account_hash,label,region,currency,profile,overrides,"
        f"onboarded_at) VALUES ({','.join([ph] * 8)})",
        (
            source,
            account_hash,
            label,
            details["region"],
            details["currency"],
            details["profile"],
            json.dumps(details.get("overrides") or {}),
            utc_now(),
        ),
    )


def onboard(settings, name: str, details: dict, sample: str, **options):
    """Register one account of a bank from one of its statements, and create its inbox folder.

    The statement must parse completely with the chosen region, currency and layout; only then are the
    account's profile and hash stored. Nothing is loaded. Returns the result of the check.
    """
    label = folder_names((options.get("label", "main"),))[0]
    environ = options.get("environ")
    block = settings.bank_sources.get(name)
    if block and block["region"] != details["region"]:
        raise BseError(
            "E-BANK-SETTINGS",
            "this differs from [banks.source] in the settings file: change one of them",
        )
    keys = load_keys(environ)
    hasher = PiiHasher(keys.hmac_key, keys.hmac_key_id)
    source = source_hash(hasher, name)
    candidate = dataclasses.replace(
        _with(settings, details),
        bank_sources={k: v for k, v in settings.bank_sources.items() if k != name},
    )
    account_hash = _account_of(candidate, sample, hasher)
    repo = open_repository(settings.database, environ)
    try:
        repo.check_schema()
        if any(
            a["label"].casefold() == label.casefold() and a["account_hash"] != account_hash
            for a in accounts(repo, source)
        ):
            raise BseError("E-BANK-SETTINGS", "another account of this bank already has that label")
    finally:
        repo.close()
    run_extract = importlib.import_module(".pipeline", __package__).run_extract
    result = run_extract(
        candidate,
        build_context(candidate),
        sample,
        bank=name,
        enrol_account=True,
        onboarding=True,
        defer_file_routing=True,
        environ=environ,
    )
    if result.status == "DRY_RUN":
        repo = open_repository(settings.database, environ)
        try:
            save(repo, source, account_hash, label, details)
        finally:
            repo.close()
        (Path(settings.files["inbox"]).expanduser() / name / label).mkdir(
            mode=0o700, parents=True, exist_ok=True
        )
    return result
