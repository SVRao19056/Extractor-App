"""Checksum validators used to cut false positives (LLD 4.5). Verified with public example numbers."""

from __future__ import annotations

NIF_DIGITS = 9  # Portuguese tax numbers contain nine digits.
NIB_DIGITS = 21  # Portuguese NIB values contain twenty-one digits.
NIB_CHECK_BASE = 98  # The NIB check calculation starts from the ISO 7064 base.
IBAN_MIN_DIGITS = 15  # Minimum supported IBAN length for checksum validation.
IBAN_MAX_DIGITS = 34  # Maximum supported IBAN length for checksum validation.
LUHN_MIN_DIGITS = 13  # Minimum card-number length accepted by the Luhn validator.
LUHN_MAX_DIGITS = 19  # Maximum card-number length accepted by the Luhn validator.
ABA_DIGITS = 9  # United States routing numbers contain nine digits.
AADHAAR_DIGITS = 12  # Aadhaar identifiers contain twelve digits.
CHECK_DIVISOR_THRESHOLD = 10  # Check values at or above ten normalize to zero.


def nif_ok(digits: str) -> bool:
    """Portuguese tax number: 9 digits, weights 9..2, check = 11 - (sum mod 11), 0 if 10 or 11."""
    if len(digits) != NIF_DIGITS or not digits.isascii() or not digits.isdigit():
        return False
    total = sum(int(c) * w for c, w in zip(digits[:8], range(9, 1, -1), strict=False))
    check = 11 - (total % 11)
    return (0 if check >= CHECK_DIVISOR_THRESHOLD else check) == int(digits[8])


def nib_ok(digits: str) -> bool:
    """Portuguese NIB: 21 digits, check = 98 - ((first 19 digits * 100) mod 97)."""
    if len(digits) != NIB_DIGITS or not digits.isascii() or not digits.isdigit():
        return False
    return 98 - ((int(digits[:19]) * 100) % 97) == int(digits[19:])


def iban_ok(value: str) -> bool:
    s = value.replace(" ", "").upper()
    if (
        not IBAN_MIN_DIGITS <= len(s) <= IBAN_MAX_DIGITS
        or not s.isascii()
        or not s.isalnum()
        or not s[:2].isalpha()
        or not s[2:4].isdigit()
    ):
        return False
    rearranged = s[4:] + s[:4]
    return int("".join(str(int(c, 36)) for c in rearranged)) % 97 == 1


def luhn_ok(digits: str) -> bool:
    if (
        not LUHN_MIN_DIGITS <= len(digits) <= LUHN_MAX_DIGITS
        or not digits.isascii()
        or not digits.isdigit()
    ):
        return False
    d = [int(c) for c in digits][::-1]
    return (sum(d[0::2]) + sum(sum(divmod(2 * x, 10)) for x in d[1::2])) % 10 == 0


def aba_ok(digits: str) -> bool:
    """US routing number: weighted sum 3-7-1 divisible by ten."""
    total = sum(int(d) * w for d, w in zip(digits, (3, 7, 1) * 3, strict=False))
    return len(digits) == ABA_DIGITS and total > 0 and total % 10 == 0


_VERHOEFF_D = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
    [1, 2, 3, 4, 0, 6, 7, 8, 9, 5],
    [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
    [3, 4, 0, 1, 2, 8, 9, 5, 6, 7],
    [4, 0, 1, 2, 3, 9, 5, 6, 7, 8],
    [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
    [6, 5, 9, 8, 7, 1, 0, 4, 3, 2],
    [7, 6, 5, 9, 8, 2, 1, 0, 4, 3],
    [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
    [9, 8, 7, 6, 5, 4, 3, 2, 1, 0],
]
_VERHOEFF_P = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
    [1, 5, 7, 6, 2, 8, 3, 0, 9, 4],
    [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
    [8, 9, 1, 6, 0, 4, 3, 5, 2, 7],
    [9, 4, 5, 3, 1, 2, 6, 8, 7, 0],
    [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
    [2, 7, 9, 3, 8, 0, 6, 4, 1, 5],
    [7, 0, 4, 6, 9, 1, 3, 2, 5, 8],
]


def aadhaar_ok(digits: str) -> bool:
    """India's Aadhaar number: 12 digits with a Verhoeff check digit."""
    check = 0
    for position, digit in enumerate(reversed(digits)):
        check = _VERHOEFF_D[check][_VERHOEFF_P[position % 8][int(digit)]]
    return len(digits) == AADHAAR_DIGITS and check == 0
