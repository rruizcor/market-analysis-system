"""Validate the label payload rules in tools/payload_reference.py.

The two things under test carry real clinical weight:

* The check character must catch the mistakes humans actually make when reading
  or keying an accession number. The sweeps below are exhaustive over every
  single-character substitution and every adjacent transposition for a set of
  realistic identifiers -- ISO/IEC 7064 MOD 37,36 guarantees 100% detection of
  both, so anything less than 100% here means the implementation is wrong.

* The PHI screen must fire on direct identifiers and stay quiet on ordinary
  accession numbers. A screen that cries wolf gets bypassed, so the
  false-positive tests matter as much as the true-positive ones.
"""

from __future__ import annotations

import itertools
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import payload_reference as pr  # noqa: E402

REALISTIC_IDS = [
    "26-0001",
    "26-0001-D1",
    "26-0001-R1",
    "C260806001",
    "MAS2600014",
    "SPEC26080601",
    "P26-0042-D03",
    "A1",
    "0000000001X",
    "26.0001.D1",
]


# --------------------------------------------------------------------------
# Check character
# --------------------------------------------------------------------------


def test_check_character_is_in_the_alphabet():
    for identifier in REALISTIC_IDS:
        assert pr.check_character(identifier) in pr.ALPHABET


def test_check_character_is_deterministic():
    for identifier in REALISTIC_IDS:
        assert pr.check_character(identifier) == pr.check_character(identifier)


def test_verify_accepts_correctly_checked_payloads():
    for identifier in REALISTIC_IDS:
        checked = identifier + pr.check_character(identifier)
        assert pr.verify_check_character(checked), checked


def test_verify_rejects_wrong_check_character():
    for identifier in REALISTIC_IDS:
        correct = pr.check_character(identifier)
        for candidate in pr.ALPHABET:
            if candidate == correct:
                continue
            assert not pr.verify_check_character(identifier + candidate)


def test_detects_every_single_character_substitution():
    """MOD 37,36 detects 100% of single-character substitutions."""
    missed = []
    for identifier in REALISTIC_IDS:
        checked = identifier + pr.check_character(identifier)
        for pos, original in enumerate(checked):
            if original in pr.SEPARATORS:
                # Separator placement is fixed by the payload template and is
                # excluded from the computation by design, so substituting one
                # is out of scope for the check character.
                continue
            for replacement in pr.ALPHABET:
                if replacement == original:
                    continue
                corrupted = checked[:pos] + replacement + checked[pos + 1:]
                if pr.verify_check_character(corrupted):
                    missed.append((checked, pos, original, replacement))
    assert not missed, f"{len(missed)} undetected substitutions, e.g. {missed[:5]}"


def test_detects_every_adjacent_transposition():
    """MOD 37,36 detects 100% of transpositions of two adjacent characters."""
    missed = []
    for identifier in REALISTIC_IDS:
        checked = identifier + pr.check_character(identifier)
        for pos in range(len(checked) - 1):
            a, b = checked[pos], checked[pos + 1]
            if a == b:
                continue
            if a in pr.SEPARATORS or b in pr.SEPARATORS:
                continue
            swapped = (checked[:pos] + b + a + checked[pos + 2:])
            if pr.verify_check_character(swapped):
                missed.append((checked, pos, a, b))
    assert not missed, f"{len(missed)} undetected transpositions, e.g. {missed[:5]}"


def test_check_character_distributes_across_the_alphabet():
    """A constant or near-constant check character would be a silent failure."""
    seen = {pr.check_character(f"26-{n:04d}") for n in range(1, 500)}
    assert len(seen) >= 30, f"only {len(seen)} distinct check characters"


def test_separators_do_not_affect_the_check_character():
    assert pr.check_character("260001D1") == pr.check_character("26-0001-D1")
    assert pr.check_character("260001D1") == pr.check_character("26.0001.D1")


def test_check_character_rejects_out_of_alphabet_input():
    with pytest.raises(pr.PayloadError):
        pr.check_character("lowercase")


def test_verify_rejects_too_short_and_separator_terminated():
    assert not pr.verify_check_character("")
    assert not pr.verify_check_character("A")
    assert not pr.verify_check_character("26-0001-")


# --------------------------------------------------------------------------
# PHI screen -- must fire
# --------------------------------------------------------------------------


@pytest.mark.parametrize("payload,fragment", [
    ("123456789", "Social Security"),
    ("123-45-6789", "Social Security"),
    ("1980-01-31", "calendar date"),
    ("01-31-1980", "calendar date"),
    ("31.01.1980", "calendar date"),
    ("19800131", "calendar date"),
    ("01311980", "calendar date"),
    ("MRN-4471", "direct patient identifier"),
    ("DOB-1980", "direct patient identifier"),
    ("PATIENT-12", "direct patient identifier"),
    ("SSN", "direct patient identifier"),
    ("NAME-SMITH", "direct patient identifier"),
    ("4155550142", "telephone number"),
])
def test_phi_screen_fires(payload, fragment):
    reason = pr.screen_payload_for_phi(payload)
    assert reason, f"{payload!r} was not flagged"
    assert fragment.lower() in reason.lower(), reason


def test_validate_rejects_flagged_payloads():
    ok, message = pr.validate_payload("123-45-6789")
    assert not ok
    assert "Refusing to encode" in message


# --------------------------------------------------------------------------
# PHI screen -- must stay quiet
# --------------------------------------------------------------------------


@pytest.mark.parametrize("payload", [
    "26-0001",
    "26-0001-D1",
    "26-0001-R1",
    "C260806001",
    "MAS26000142K",
    "SPEC26080601",
    "P26-0042-D03",
    "A1",
    "24-9999-R12",
    "26-0001-DNA1",
    "LAB-26-0001",
    "0001",
    "12345678901",     # eleven digits: not SSN- or phone-shaped
    "1234567",         # seven digits
])
def test_phi_screen_stays_quiet_on_accession_numbers(payload):
    assert pr.screen_payload_for_phi(payload) == "", payload


def test_generated_payloads_are_never_self_rejected():
    """Anything build_payload produces must survive its own validation.

    If the check character could push a payload into a PHI-shaped string, the
    add-in would refuse identifiers it had just created.
    """
    rejected = []
    for n in range(1, 2000):
        for aliquot in ("", "D1", "R1", "D12"):
            payload, ok, message = pr.build_payload(f"26-{n:04d}", aliquot)
            if not ok:
                rejected.append((n, aliquot, message))
    assert not rejected, f"{len(rejected)} self-rejections, e.g. {rejected[:3]}"


def test_nine_digit_screen_does_not_catch_structured_accessions():
    """The nine-digit SSN rule is the likeliest source of false positives.

    '26-0001-D125' contains nine digits but is plainly an accession number, and
    rejecting it would push staff to disable the screen.
    """
    for payload in ("26-0001-D125", "C260806001", "26-0042-R119"):
        assert pr.screen_payload_for_phi(payload) == "", payload
    # A bare nine-digit run is still refused.
    assert pr.screen_payload_for_phi("123456789") != ""


def test_numeric_shape_rules_only_apply_to_letter_free_payloads():
    assert pr.screen_payload_for_phi("4155550142") != ""
    assert pr.screen_payload_for_phi("A4155550142") == ""
    assert pr.screen_payload_for_phi("1980-01-31") != ""
    assert pr.screen_payload_for_phi("1980-01-31D") == ""


def test_token_rules_apply_even_with_letters_present():
    """Token rules must not be weakened by the letter-free restriction."""
    for payload in ("MRN-4471", "DOB-1980", "NAME-SMITH", "PATIENT-12"):
        assert pr.screen_payload_for_phi(payload) != "", payload


# --------------------------------------------------------------------------
# Normalisation, validation and construction
# --------------------------------------------------------------------------


@pytest.mark.parametrize("raw,expected", [
    ("  26-0001  ", "26-0001"),
    ("26_0001", "26-0001"),
    ("26/0001", "26-0001"),
    ("26 0001", "26-0001"),
    ("26--0001", "26-0001"),
    ("-26-0001-", "26-0001"),
    ("c260806001", "C260806001"),
    ("", ""),
    ("---", ""),
])
def test_normalise_identifier(raw, expected):
    assert pr.normalise_identifier(raw) == expected


def test_build_payload_appends_a_valid_check_character():
    payload, ok, message = pr.build_payload("26-0001", "D1")
    assert ok, message
    assert payload.startswith("26-0001-D1")
    assert len(payload) == len("26-0001-D1") + 1
    assert pr.verify_check_character(payload)


def test_build_payload_without_check_character():
    payload, ok, _ = pr.build_payload("26-0001", "D1", append_check=False)
    assert ok
    assert payload == "26-0001-D1"


def test_build_payload_requires_a_case_number():
    payload, ok, message = pr.build_payload("", "D1")
    assert not ok
    assert "Case number is empty" in message
    assert payload == ""


def test_build_payload_rejects_disallowed_characters():
    _, ok, message = pr.build_payload("26*0001")
    assert not ok
    assert "not allowed" in message


def test_build_payload_rejects_overlong_identifiers():
    _, ok, message = pr.build_payload("2" * 30)
    assert not ok
    assert "limit is" in message


def test_length_cap_leaves_room_for_the_check_character():
    """A payload at the cap must not be rejected only after the check is added."""
    body = "A" * (pr.PAYLOAD_MAX_LENGTH - 1)
    payload, ok, message = pr.build_payload(body)
    assert ok, message
    assert len(payload) == pr.PAYLOAD_MAX_LENGTH


def test_payload_fits_a_small_qr_symbol():
    """Every payload we generate must fit QR version 1-2, or labels won't scan.

    docs/LABEL-GEOMETRY.md sets the module-size budget; this test enforces the
    consequence of it.
    """
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
    import qr_reference as qr  # noqa: PLC0415

    worst = 0
    for n in (1, 42, 1234, 9999):
        for aliquot in ("", "D1", "R1", "D12"):
            payload, ok, _ = pr.build_payload(f"26-{n:04d}", aliquot)
            assert ok
            version = qr.choose_version(payload, qr.ECL_Q,
                                        qr.choose_mode(payload))
            worst = max(worst, version)
            assert version <= 2, (
                f"{payload!r} needs QR version {version} at ECC Q; a cryo label "
                f"cannot carry more than version 2 legibly"
            )
    assert worst >= 1


def test_max_length_payload_still_fits_version_2_at_ecc_q():
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
    import qr_reference as qr  # noqa: PLC0415

    payload = "A" * pr.PAYLOAD_MAX_LENGTH
    version = qr.choose_version(payload, qr.ECL_Q, qr.choose_mode(payload))
    assert version <= 2, (
        f"PAYLOAD_MAX_LENGTH of {pr.PAYLOAD_MAX_LENGTH} needs QR version "
        f"{version} at ECC Q; lower the cap or the labels will not scan"
    )
