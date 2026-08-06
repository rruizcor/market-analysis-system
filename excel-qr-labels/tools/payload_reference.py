"""Reference implementation of the label payload rules.

Mirrors src/vba/modPayload.bas. Two things here are worth validating rather than
trusting:

* **The check character.** It is the control that turns a misread or mistyped
  accession number into a rejected scan instead of a silent swap between two
  real specimens. A check character that is subtly wrong is worse than none: it
  will reject valid labels at the bench, and staff will learn to bypass it.
  ISO/IEC 7064 MOD 37,36 is used because it provably detects every single
  character substitution and every transposition of two adjacent characters --
  the two mistakes a human hand-keying an identifier actually makes.

* **The PHI screen.** It is a backstop against a mis-mapped spreadsheet column,
  so it must not fire on ordinary accession numbers (staff would learn to
  ignore it) and must fire on identifiers that must never reach a tube.

tests/test_payload_reference.py pins both, including exhaustive
substitution/transposition sweeps.
"""

from __future__ import annotations

import re
from datetime import date

ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"

PAYLOAD_ALLOWED = set("0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ-.")

PAYLOAD_MAX_LENGTH = 20

# Characters that are payload formatting rather than identifier content. They are
# excluded from the check-character computation, so their placement is not
# protected -- it is fixed by the payload template instead.
SEPARATORS = "-."

PHI_TOKENS = (
    "MRN SSN DOB NAME PATIENT BIRTH PHONE ADDRESS EMAIL INSURANCE "
    "MEDICARE MEDICAID"
).split()


class PayloadError(ValueError):
    pass


def normalise_identifier(value: str) -> str:
    """Uppercase, trim, and collapse separators to a single hyphen."""
    s = str(value).strip().upper()
    for ch in " _/":
        s = s.replace(ch, "-")
    while "--" in s:
        s = s.replace("--", "-")
    return s.strip("-")


# --------------------------------------------------------------------------
# ISO/IEC 7064 MOD 37,36 check character
# --------------------------------------------------------------------------


def _check_body(payload: str) -> str:
    return "".join(ch for ch in payload if ch not in SEPARATORS)


def check_character(payload: str) -> str:
    """Compute the ISO/IEC 7064 MOD 37,36 check character for `payload`.

    Separator characters are excluded; see SEPARATORS.
    """
    p = 36
    for ch in _check_body(payload):
        value = ALPHABET.find(ch)
        if value < 0:
            raise PayloadError(
                f"character {ch!r} is not in the check-character alphabet"
            )
        s = (p + value) % 36
        if s == 0:
            s = 36
        p = (2 * s) % 37
    return ALPHABET[(37 - p) % 36]


def verify_check_character(payload_with_check: str) -> bool:
    """True if the final character is the correct check character."""
    if len(payload_with_check) < 2:
        return False
    body, check = payload_with_check[:-1], payload_with_check[-1]
    if check in SEPARATORS:
        return False
    try:
        return check_character(body) == check
    except PayloadError:
        return False


# --------------------------------------------------------------------------
# PHI screen
# --------------------------------------------------------------------------


def _all_digits(s: str) -> bool:
    return bool(s) and all(c.isdigit() for c in s)


def _plausible_year(y: int) -> bool:
    return 1900 <= y <= date.today().year


def _is_month(m: int) -> bool:
    return 1 <= m <= 12


def _is_day(d: int) -> bool:
    return 1 <= d <= 31


def looks_like_ssn_pattern(s: str) -> bool:
    parts = s.split("-")
    return (len(parts) == 3
            and _all_digits(parts[0]) and len(parts[0]) == 3
            and _all_digits(parts[1]) and len(parts[1]) == 2
            and _all_digits(parts[2]) and len(parts[2]) == 4)


def looks_like_date(s: str) -> bool:
    """Recognise calendar dates without flagging two-part accession numbers.

    Deliberately conservative: '26-0001' is an accession number and must not be
    treated as a date, so only three-part values and bare 8-digit strings are
    considered.
    """
    if len(s) == 8 and _all_digits(s):
        if (_plausible_year(int(s[:4])) and _is_month(int(s[4:6]))
                and _is_day(int(s[6:]))):
            return True
        if (_is_month(int(s[:2])) and _is_day(int(s[2:4]))
                and _plausible_year(int(s[4:]))):
            return True

    for sep in ("-", "."):
        parts = s.split(sep)
        if len(parts) != 3:
            continue
        a, b, c = parts
        if not (_all_digits(a) and _all_digits(b) and _all_digits(c)):
            continue
        if len(a) == 4 and _plausible_year(int(a)) and _is_month(int(b)) \
                and _is_day(int(c)):
            return True
        if len(c) == 4 and _plausible_year(int(c)):
            if (_is_month(int(a)) and _is_day(int(b))) or \
                    (_is_day(int(a)) and _is_month(int(b))):
                return True
    return False


def contains_phi_token(s: str) -> bool:
    padded = "-" + s.replace(".", "-") + "-"
    return any(f"-{token}-" in padded for token in PHI_TOKENS)


def screen_payload_for_phi(payload: str) -> str:
    """Return a reason string if the payload looks like a direct identifier.

    The numeric-shape rules (SSN, telephone, date) apply only to payloads that
    contain no letters. This matters more than it looks: an accession number
    like ``26-0001-D125`` carries nine digits, and a screen that rejected it
    would refuse ordinary work at the bench. Staff would then have the screen
    disabled, losing the control entirely -- so a false positive here is not a
    harmless inconvenience, it is how the safeguard dies.

    Restricting to letter-free payloads is safe because every identifier this
    add-in generates carries either an alphabetic aliquot code or an
    alphanumeric check character. A bare run of digits, by contrast, is what a
    pasted SSN, telephone number or date of birth actually looks like.

    The token rules (MRN, DOB, NAME, ...) always apply -- those are unambiguous.
    """
    s = payload.upper()
    digits = "".join(c for c in s if c.isdigit())
    has_letters = any(c.isalpha() for c in s)

    if contains_phi_token(s):
        return "it names a direct patient identifier."

    if not has_letters:
        if len(digits) == 9 and digits == s:
            return "it is nine digits, the shape of a Social Security number."
        if looks_like_ssn_pattern(s):
            return ("it matches the 3-2-4 digit grouping of a Social Security "
                    "number.")
        if looks_like_date(s):
            return ("it looks like a calendar date, which on a specimen label "
                    "usually means a date of birth.")
        if len(digits) == 10 and digits == s and digits[0] >= "2":
            return "it is ten digits, the shape of a telephone number."

    return ""


# --------------------------------------------------------------------------
# Validation and construction
# --------------------------------------------------------------------------


def validate_payload(payload: str) -> tuple[bool, str]:
    """Return (ok, message). `message` is operator-facing when not ok."""
    if not payload:
        return False, "Payload is empty."
    if len(payload) > PAYLOAD_MAX_LENGTH:
        return False, (
            f'Payload "{payload}" is {len(payload)} characters; the limit is '
            f"{PAYLOAD_MAX_LENGTH}."
        )
    bad = "".join(sorted({c for c in payload if c not in PAYLOAD_ALLOWED}))
    if bad:
        return False, (
            f'Payload "{payload}" contains characters that are not allowed on '
            f"a label: {bad}."
        )
    reason = screen_payload_for_phi(payload)
    if reason:
        return False, f'Refusing to encode "{payload}": {reason}'
    return True, ""


def build_payload(case_number: str, aliquot: str = "",
                  append_check: bool = True) -> tuple[str, bool, str]:
    """Build a label payload. Returns (payload, ok, message)."""
    case_number = normalise_identifier(case_number)
    aliquot = normalise_identifier(aliquot)

    if not case_number:
        return "", False, ("Case number is empty. Every label needs a case "
                           "number.")

    raw = case_number if not aliquot else f"{case_number}-{aliquot}"

    ok, message = validate_payload(raw)
    if not ok:
        return "", False, message

    if append_check:
        raw = raw + check_character(raw)
        ok, message = validate_payload(raw)
        if not ok:
            return "", False, message

    return raw, True, ""
