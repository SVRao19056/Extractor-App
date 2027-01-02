"""M4: strict date and time parsing driven by the profile locale (FR-09)."""

from __future__ import annotations

import re
from datetime import date, datetime

from ..context import LocaleRules
from ..errors import BseError

DATE_PART_COUNT = 2  # A parsed period must contain exactly a start and end date.


def _try(text: str, formats) -> set:
    found = set()
    for fmt in formats:
        try:
            found.add(datetime.strptime(text, fmt))
        except ValueError:
            continue
    return found


def parse_date(value, locale: LocaleRules, *, field: str = "date", row: int | None = None) -> date:
    where = field + (f" row {row}" if row else "")
    if isinstance(value, datetime):
        if (value.hour, value.minute, value.second, value.microsecond) != (0, 0, 0, 0):
            raise BseError("E-PARSE-DATE-TIME", f"{where} has a time part")
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        raise BseError("E-PARSE-DATE", f"{where} has an unexpected type")
    found = {d.date() for d in _try(value.strip(), locale.date_formats)}
    if len(found) != 1:
        raise BseError("E-PARSE-DATE", f"{where} is not a valid or is an ambiguous date")
    return found.pop()


def parse_local_datetime(value, locale: LocaleRules, *, field: str = "queried_at") -> str:
    """Local time as ISO text; no zone conversion at Extract (avoids guessing DST)."""
    if isinstance(value, datetime):
        return value.replace(microsecond=0).isoformat(sep=" ")
    if not isinstance(value, str):
        raise BseError("E-PARSE-DATE", f"{field} has an unexpected type")
    fmts = [f"{f} {t}" for f in locale.date_formats for t in ("%H:%M:%S", "%H:%M")]
    found = _try(value.strip(), fmts)
    if len(found) != 1:
        raise BseError("E-PARSE-DATE", f"{field} is not a valid or is an ambiguous date and time")
    return found.pop().isoformat(sep=" ")


def parse_period(text, regex: str, locale: LocaleRules) -> tuple[date, date]:
    if not isinstance(text, str):
        raise BseError("E-PARSE-DATE", "period text missing")
    m = re.search(regex, text, re.ASCII)
    if not m or len(m.groups()) != DATE_PART_COUNT:
        raise BseError("E-PARSE-DATE", "period text does not match the profile pattern")
    a = parse_date(m.group(1), locale, field="period_from")
    b = parse_date(m.group(2), locale, field="period_to")
    if a > b:
        raise BseError("E-PARSE-DATE", "period_from is after period_to")
    return a, b
