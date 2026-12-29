"""Bank onboarding: what the application knows about each bank, on top of the settings file.

Region, currency and layout are data (region packs, layout profiles), so no code is specific to a country.
"""
from __future__ import annotations

import dataclasses
import json

from .bank import source_hash
from .errors import BseError
from .persistence import open_repository
from .persistence.base import utc_now

FIELDS = ("region", "currency", "profile", "overrides")


def registered(repo, source: str) -> dict | None:
    rows = repo._execute(f"SELECT region,currency,profile,overrides FROM bank_registry WHERE source={repo.ph}",
                         (source,))
    if not rows:
        return None
    region, currency, profile, overrides = rows[0]
    return {"region": region, "currency": currency, "profile": profile, "overrides": json.loads(overrides)}


def effective_settings(settings, name: str, source: str, environ=None):
    """The settings for one bank: its registration if onboarded, else [banks.source] or [source].

    A [banks.source."<name>"] block that contradicts the registration is an error, never silently resolved.
    """
    repo = open_repository(settings.database, environ)
    try:
        try:
            found = registered(repo, source)
        except Exception:  # noqa: BLE001 - a database that is not migrated has no registry
            found = None
    finally:
        repo.close()
    block = settings.bank_sources.get(name)
    if found is None:
        return dataclasses.replace(settings, source=block) if block else settings
    if block and any(block.get(k) != found[k] for k in FIELDS):
        raise BseError("E-BANK-SETTINGS", "the settings file and the bank's registration differ: onboard it again")
    return dataclasses.replace(settings, source=found)


def save(repo, source: str, details: dict) -> None:
    repo._execute(f"DELETE FROM bank_registry WHERE source={repo.ph}", (source,))
    repo._execute("INSERT INTO bank_registry (source,region,currency,profile,overrides,onboarded_at) "
                  f"VALUES ({','.join([repo.ph] * 6)})",
                  (source, details["region"], details["currency"], details["profile"],
                   json.dumps(details.get("overrides") or {}), utc_now()))


def onboard(settings, name: str, details: dict, sample: str, *, environ=None):
    """Register a bank from one of its statements.

    The statement must parse completely with the chosen region, currency and layout; only then are the bank's
    settings and account stored. Nothing is loaded. Returns the result of the check.
    """
    from .context import build_context
    from .pipeline import run_extract
    from .privacy.hasher import PiiHasher
    from .settings import load_keys

    block = settings.bank_sources.get(name)
    if block and any(block.get(k) != details[k] for k in FIELDS):
        raise BseError("E-BANK-SETTINGS", "this differs from [banks.source] in the settings file: change one of them")
    candidate = dataclasses.replace(settings, source=details, bank_sources={
        k: v for k, v in settings.bank_sources.items() if k != name})
    result = run_extract(candidate, build_context(candidate), sample, bank=name, enrol_account=True,
                         onboarding=True, defer_file_routing=True, environ=environ)
    if result.status == "DRY_RUN":
        keys = load_keys(environ)
        source = source_hash(PiiHasher(keys.hmac_key, keys.hmac_key_id), name)
        repo = open_repository(settings.database, environ)
        try:
            save(repo, source, details)
        finally:
            repo.close()
    return result
