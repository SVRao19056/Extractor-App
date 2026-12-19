from __future__ import annotations

import re
from datetime import date
from pathlib import Path


MONTH_SUFFIX = re.compile(r"^[A-Za-z]{3}(?:-\d{2}(?:_\d{2})?)?\.xlsx$", re.IGNORECASE)


def next_report_path(directory: Path, report_date: date) -> Path:
    """Return the next unique report name.

    The first report in a month is MMM.xlsx. Later runs use MMM-DD.xlsx,
    and later runs on the same day use MMM-DD_##.xlsx.
    """
    directory.mkdir(parents=True, exist_ok=True)
    month = report_date.strftime("%b")
    first = directory / f"{month}.xlsx"
    if not first.exists() and not any(p.is_file() and p.name.lower().startswith(month.lower())
                                      and MONTH_SUFFIX.match(p.name) for p in directory.iterdir()):
        return first

    day = directory / f"{month}-{report_date.day:02d}.xlsx"
    if not day.exists():
        return day

    count = 2
    while (directory / f"{month}-{report_date.day:02d}_{count:02d}.xlsx").exists():
        count += 1
    return directory / f"{month}-{report_date.day:02d}_{count:02d}.xlsx"
