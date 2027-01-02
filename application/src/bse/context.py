"""M2: SourceContext from the user's region, currency and layout profile (ADR-05, FR-02, FR-10, FR-11)."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .configfile import find_config
from .errors import BseError
from .settings import Settings, read_config

_REGION = re.compile(r"^[A-Z]{2}$")
_CURRENCY = re.compile(r"^[A-Z]{3}$")
_PROFILE = re.compile(r"^[a-z0-9_]{3,64}$")
_OVERRIDABLE = {"decimal_separator", "thousands_separators"}


@dataclass(frozen=True)
class CurrencyInfo:
    code: str
    exponent: int


@dataclass(frozen=True)
class LocaleRules:
    language: str
    decimal_separator: str
    thousands_separators: tuple
    negative_styles: tuple
    date_formats: tuple
    day_first: bool
    timezone: str
    digit_grouping: str = "thousands"  # or "indian": 1,23,45,678


@dataclass(frozen=True)
class SourceProfile:
    profile_id: str
    version: str
    header_row: int
    row_order: str
    columns: dict  # canonical field -> source heading (ordered)
    header_pairs: tuple  # ((label_row, value_row), ...)
    header_labels: dict  # source label -> canonical field
    header_required: tuple
    period_regex: str


@dataclass(frozen=True)
class RegionPack:
    region_code: str
    version: str
    usual_currencies: tuple
    rules: tuple  # raw rule dicts from the pack


@dataclass(frozen=True)
class SourceContext:
    region_code: str
    currency: CurrencyInfo
    profile: SourceProfile
    locale: LocaleRules
    region_pack: RegionPack
    currency_table_date: str
    warnings: tuple


def _date_formats_ok(formats, day_first: bool) -> None:
    for fmt in formats:
        if "%y" in fmt:
            raise BseError("E-CFG-LOCALE-AMBIGUOUS", "two-digit years are not allowed")
        d, m, y = fmt.find("%d"), fmt.find("%m"), fmt.find("%Y")
        if y != -1 and y < min(x for x in (d, m) if x != -1):
            continue  # year-first (ISO) formats are unambiguous
        if day_first and d != -1 and m != -1 and m < d:
            raise BseError("E-CFG-LOCALE-AMBIGUOUS", "date format conflicts with day_first")


def _validate_source(src):
    region, currency, profile_id = src["region"], src["currency"], src["profile"]
    if not isinstance(region, str) or not _REGION.match(region):
        raise BseError("E-CFG-REGION-UNSUPPORTED", "region must be an ISO 3166-1 alpha-2 code")
    if not isinstance(currency, str) or not _CURRENCY.match(currency):
        raise BseError("E-CFG-CURRENCY-UNKNOWN", "currency must be an ISO 4217 code")
    if not isinstance(profile_id, str) or not _PROFILE.match(profile_id):
        raise BseError("E-CFG-PROFILE-MISMATCH", "profile id has an invalid form")
    return region, currency, profile_id


def _apply_locale_overrides(src, profile, loc):
    overrides = src.get("overrides") or {}
    if not overrides:
        return
    if not profile.get("allow_locale_override", False) or set(overrides) - _OVERRIDABLE:
        raise BseError("E-CFG-NOT-ALLOWED", "locale overrides are not permitted by this profile")
    loc.update(overrides)


def build_context(settings: Settings) -> SourceContext:
    src = settings.source
    region, currency, profile_id = _validate_source(src)

    cdir = settings.config_dir
    pack_path = find_config(cdir / "regions", region)
    if not pack_path.is_file():
        raise BseError("E-CFG-REGION-UNSUPPORTED", f"no region pack for {region}")
    table = read_config(find_config(cdir / "reference", "currencies"))
    exps = {c["code"]: c["exponent"] for c in table.get("currency", [])}
    if currency not in exps:
        raise BseError("E-CFG-CURRENCY-UNKNOWN", f"{currency} is not in the currency table")
    prof_path = find_config(cdir / "profiles", profile_id)
    if not prof_path.is_file():
        raise BseError("E-CFG-PROFILE-MISMATCH", f"profile {profile_id} not found")

    pdata = read_config(prof_path)
    p = pdata["profile"]
    if region not in p["supported_regions"] or currency not in p["supported_currencies"]:
        raise BseError(
            "E-CFG-PROFILE-MISMATCH", "profile does not support this region and currency"
        )

    loc = dict(pdata["locale"])
    _apply_locale_overrides(src, p, loc)
    seps = tuple(loc["thousands_separators"])
    dec = loc["decimal_separator"]
    if len(dec) != 1 or dec in seps or any(len(s) != 1 for s in seps):
        raise BseError(
            "E-CFG-LOCALE-AMBIGUOUS", "decimal separator clashes with a thousands separator"
        )
    _date_formats_ok(loc["date_formats"], bool(loc["day_first"]))
    locale = LocaleRules(
        loc["language"],
        dec,
        seps,
        tuple(loc["negative_styles"]),
        tuple(loc["date_formats"]),
        bool(loc["day_first"]),
        loc["timezone"],
        loc.get("digit_grouping", "thousands"),
    )
    if locale.digit_grouping not in ("thousands", "indian"):
        raise BseError("E-CFG-LOCALE-AMBIGUOUS", "digit_grouping must be 'thousands' or 'indian'")

    hb = pdata["header_block"]
    profile = SourceProfile(
        profile_id=p["id"],
        version=p["version"],
        header_row=int(p["header_row"]),
        row_order=p["row_order"],
        columns=dict(pdata["columns"]),
        header_pairs=tuple(tuple(x) for x in hb["pairs"]),
        header_labels=dict(hb["labels"]),
        header_required=tuple(hb["required"]),
        period_regex=hb["period_regex"],
    )
    if profile.row_order not in ("asc", "desc") or profile.profile_id != profile_id:
        raise BseError("E-CFG-PROFILE-MISMATCH", "profile content is inconsistent")

    rdata = read_config(pack_path)
    pack = RegionPack(
        rdata["region"]["code"],
        rdata["region"]["version"],
        tuple(rdata["region"]["usual_currencies"]),
        tuple(rdata.get("rule", [])),
    )
    if pack.region_code != region:
        raise BseError("E-CFG-REGION-UNSUPPORTED", "region pack code mismatch")
    warnings = ("W-CFG-UNUSUAL-CURRENCY",) if currency not in pack.usual_currencies else ()
    return SourceContext(
        region,
        CurrencyInfo(currency, int(exps[currency])),
        profile,
        locale,
        pack,
        str(table.get("table_date", "")),
        warnings,
    )
