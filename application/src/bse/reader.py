"""M3: input guard and read-only workbook access (SEC-04, SEC-05). The workbook is untrusted."""

from __future__ import annotations

import hashlib
import zipfile
from pathlib import Path

import openpyxl
import openpyxl.xml as oxml

from .errors import BseError

CONTROL_CHAR_LIMIT = 0x20  # The first printable ASCII character is the control-character boundary.


def locate(file_arg: str, inbox: Path) -> Path:
    """Path checks (LLD 4.2 step 1). A file that passes may be quarantined if later checks fail."""
    inbox_r = Path(inbox).expanduser().resolve()
    candidate = Path(file_arg).expanduser()
    if not candidate.is_absolute() and (candidate.parent == Path(".") or not candidate.exists()):
        candidate = inbox_r / candidate  # names and '<bank folder>/name' are looked up in the inbox
    if candidate.is_symlink():
        raise BseError("E-FILE-PATH", "symbolic links are not accepted")
    try:
        resolved = candidate.resolve(strict=True)
    except (FileNotFoundError, OSError):
        raise BseError("E-FILE-PATH", "file not found") from None
    if not resolved.is_file() or not resolved.is_relative_to(inbox_r):
        raise BseError("E-FILE-PATH", "file is not a regular file inside the inbox")
    return resolved


def check_file(resolved: Path, limits: dict) -> None:
    """Content checks (LLD 4.2 steps 2 to 5), stopping at the first failure."""
    if resolved.suffix.lower() != ".xlsx":
        raise BseError("E-FILE-FORMAT", "only .xlsx is accepted")
    with resolved.open("rb") as fh:
        if fh.read(4) != b"PK\x03\x04":
            raise BseError("E-FILE-FORMAT", "not a zip-based workbook")
    if resolved.stat().st_size > limits["max_file_bytes"]:
        raise BseError("E-FILE-TOO-LARGE", "file exceeds max_file_bytes")
    try:
        with zipfile.ZipFile(resolved) as zf:
            infos = zf.infolist()
            if len(infos) > limits["max_zip_entries"]:
                raise BseError("E-FILE-STRUCTURE", "too many zip entries")
            total = 0
            for info in infos:
                name = info.filename
                if name.startswith("/") or "\\" in name or ".." in name.split("/"):
                    raise BseError("E-FILE-STRUCTURE", "unsafe entry name")
                total += info.file_size
                if (
                    info.compress_size
                    and info.file_size / info.compress_size > limits["max_compression_ratio"]
                ):
                    raise BseError("E-FILE-STRUCTURE", "compression ratio too high")
                low = name.lower()
                if low == "xl/vbaproject.bin":
                    raise BseError("E-FILE-MACRO", "macros are not accepted")
                if low.startswith("xl/externallinks/"):
                    raise BseError("E-FILE-LINKS", "external links are not accepted")
            if total > limits["max_uncompressed_bytes"]:
                raise BseError("E-FILE-STRUCTURE", "uncompressed size too large")
    except zipfile.BadZipFile:
        raise BseError("E-FILE-STRUCTURE", "not a valid zip container") from None


def guard(file_arg: str, inbox: Path, limits: dict) -> Path:
    resolved = locate(file_arg, inbox)
    check_file(resolved, limits)
    return resolved


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def check_cells(rows: list, limits: dict) -> None:
    """Cell text limits. Valid XML cannot carry most control characters, so this is defence in depth."""
    for row in rows:
        for cell in row:
            if isinstance(cell, str):
                if len(cell) > limits["max_cell_chars"]:
                    raise BseError("E-PARSE-TOO-LONG", "a cell exceeds max_cell_chars")
                if any(ord(ch) < CONTROL_CHAR_LIMIT and ch not in "\t\n\r" for ch in cell):
                    raise BseError("E-PARSE-CONTROL-CHAR", "a cell contains control characters")


def read_rows(path: Path, limits: dict, header_row: int) -> list[tuple]:
    """First sheet only, values only, formulas never evaluated. Returns rows from sheet row 1."""
    if not getattr(oxml, "DEFUSEDXML", False):
        raise BseError(
            "E-CFG-MISSING", "defusedxml is not active in openpyxl: refusing to parse (fail closed)"
        )
    try:
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True, keep_links=False)
    except Exception as exc:  # noqa: BLE001 - message may echo content, so map to a code only
        raise BseError(
            "E-FILE-STRUCTURE", f"workbook could not be opened ({type(exc).__name__})"
        ) from None
    try:
        ws = wb.worksheets[0]
        rows: list[tuple] = []
        for row in ws.iter_rows(min_row=1, max_col=limits["max_columns"], values_only=True):
            rows.append(row)
            if len(rows) > limits["max_rows"] + header_row:
                raise BseError("E-FILE-TOO-LARGE", "too many rows")
        while rows and all(c is None or (isinstance(c, str) and not c.strip()) for c in rows[-1]):
            rows.pop()
    except BseError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise BseError(
            "E-FILE-STRUCTURE", f"sheet could not be read ({type(exc).__name__})"
        ) from None
    finally:
        wb.close()
    check_cells(rows, limits)
    return rows
