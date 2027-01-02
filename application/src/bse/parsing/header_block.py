"""M4: header block (label row followed by value row) into canonical fields (FR-06)."""

from __future__ import annotations

import re
import unicodedata

from ..context import SourceProfile
from ..errors import BseError


def norm_heading(value) -> str:
    """NFC, trimmed, whitespace collapsed, case-folded (never NFKC: keeps ordinal signs distinct)."""
    s = unicodedata.normalize("NFC", str(value)).strip()
    return re.sub(r"\s+", " ", s).casefold()


def extract_header_block(rows: list, profile: SourceProfile) -> tuple[dict, int]:
    """Return ({canonical_field: raw_value}, unknown_label_count)."""
    labels = {norm_heading(k): v for k, v in profile.header_labels.items()}
    fields: dict = {}
    unknown = 0
    for label_row, value_row in profile.header_pairs:
        if label_row > len(rows) or value_row > len(rows):
            raise BseError(
                "E-LAYOUT-MISSING-LABEL", "header block is shorter than the profile expects"
            )
        lrow, vrow = rows[label_row - 1], rows[value_row - 1]
        for col, label in enumerate(lrow):
            if label is None or (isinstance(label, str) and not label.strip()):
                continue
            canon = labels.get(norm_heading(label))
            if canon is None:
                unknown += 1
                continue
            if canon in fields:
                raise BseError("E-LAYOUT-HEADER-MISMATCH", f"label for {canon} appears twice")
            fields[canon] = vrow[col] if col < len(vrow) else None
    missing = [f for f in profile.header_required if f not in fields or fields[f] in (None, "")]
    if missing:
        raise BseError(
            "E-LAYOUT-MISSING-LABEL", "required header fields missing: " + ", ".join(missing)
        )
    return fields, unknown
