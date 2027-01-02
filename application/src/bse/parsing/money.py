"""M4: strict, locale-driven money parsing into integer minor units (ADR-06, FR-09, FR-11)."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from ..context import LocaleRules
from ..errors import BseError

_PLAIN_CACHE: dict = {}


def _pattern(locale: LocaleRules):
    key = (locale.decimal_separator, locale.thousands_separators, locale.digit_grouping)
    if key not in _PLAIN_CACHE:
        dec = re.escape(locale.decimal_separator)
        sep = "[" + "".join(re.escape(s) for s in locale.thousands_separators) + "]"
        grouped = (
            rf"\d{{1,2}}(?:{sep}\d{{2}})*{sep}\d{{3}}"
            if locale.digit_grouping == "indian"
            else rf"\d{{1,3}}(?:{sep}\d{{3}})+"
        )
        _PLAIN_CACHE[key] = re.compile(
            rf"^(?P<int>\d+|{grouped})(?:{dec}(?P<frac>\d+))?$", re.ASCII
        )
    return _PLAIN_CACHE[key]


def _to_minor(d: Decimal, exponent: int) -> int:
    scaled = d.scaleb(exponent)
    if scaled != scaled.to_integral_value():
        raise BseError("E-PARSE-PRECISION", "more decimals than the currency allows")
    return int(scaled)


def _strip_sign(text: str, styles: tuple) -> tuple[str, bool]:
    if "parentheses" in styles and text.startswith("(") and text.endswith(")"):
        return text[1:-1].strip(), True
    if "leading_minus" in styles and text.startswith("-"):
        return text[1:].strip(), True
    if "trailing_minus" in styles and text.endswith("-"):
        return text[:-1].strip(), True
    if text.startswith("+"):
        return text[1:].strip(), False
    return text, False


def parse_money(value, exponent: int, locale: LocaleRules, **options):
    """Return integer minor units. Never raises with the offending value in the message."""
    optional = options.get("optional", False)
    field = options.get("field", "amount")
    row = options.get("row")
    where = f"{field}" + (f" row {row}" if row else "")
    if value is None or (isinstance(value, str) and not value.strip()):
        if optional:
            return None
        raise BseError("E-PARSE-MONEY", f"{where} is empty")
    if isinstance(value, bool):
        raise BseError("E-PARSE-MONEY", f"{where} has an unexpected type")
    if isinstance(value, int):
        return _to_minor(Decimal(value), exponent)
    if isinstance(value, Decimal):
        return _to_minor(value, exponent)
    if isinstance(value, float):
        try:
            return _to_minor(
                Decimal(repr(value)), exponent
            )  # W-PARSE-NUMERIC-CELL counted by caller
        except BseError as e:
            raise BseError(e.code, where) from None
    if not isinstance(value, str):
        raise BseError("E-PARSE-MONEY", f"{where} has an unexpected type")

    text, negative = _strip_sign(value.strip(), locale.negative_styles)
    m = _pattern(locale).match(text)
    if not m:
        raise BseError("E-PARSE-MONEY", f"{where} does not match the locale number format")
    int_part = m.group("int")
    used = {c for c in int_part if not c.isdigit()}
    if len(used) > 1:
        raise BseError("E-PARSE-MONEY", f"{where} mixes thousands separators")
    frac = m.group("frac") or ""
    if len(frac) > exponent:
        raise BseError("E-PARSE-PRECISION", f"{where} has more decimals than the currency allows")
    digits = re.sub(r"\D", "", int_part) + frac.ljust(exponent, "0")
    try:
        minor = int(Decimal(digits))
    except InvalidOperation:
        raise BseError("E-PARSE-MONEY", where) from None
    return -minor if negative else minor
