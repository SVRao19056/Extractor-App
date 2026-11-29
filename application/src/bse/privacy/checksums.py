"""Checksum validators used to cut false positives (LLD 4.5). Verified with public example numbers."""
from __future__ import annotations


def nif_ok(digits: str) -> bool:
    """Portuguese tax number: 9 digits, weights 9..2, check = 11 - (sum mod 11), 0 if 10 or 11."""
    if len(digits) != 9 or not digits.isascii() or not digits.isdigit():
        return False
    total = sum(int(c) * w for c, w in zip(digits[:8], range(9, 1, -1)))
    check = 11 - (total % 11)
    return (0 if check >= 10 else check) == int(digits[8])


def nib_ok(digits: str) -> bool:
    """Portuguese NIB: 21 digits, check = 98 - ((first 19 digits * 100) mod 97)."""
    if len(digits) != 21 or not digits.isascii() or not digits.isdigit():
        return False
    return 98 - ((int(digits[:19]) * 100) % 97) == int(digits[19:])


def iban_ok(value: str) -> bool:
    s = value.replace(" ", "").upper()
    if not 15 <= len(s) <= 34 or not s.isascii() or not s.isalnum() or not s[:2].isalpha() or not s[2:4].isdigit():
        return False
    rearranged = s[4:] + s[:4]
    return int("".join(str(int(c, 36)) for c in rearranged)) % 97 == 1


def luhn_ok(digits: str) -> bool:
    if not 13 <= len(digits) <= 19 or not digits.isascii() or not digits.isdigit():
        return False
    d = [int(c) for c in digits][::-1]
    return (sum(d[0::2]) + sum(sum(divmod(2 * x, 10)) for x in d[1::2])) % 10 == 0
