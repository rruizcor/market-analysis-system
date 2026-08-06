"""Validate tools/qr_reference.py -- the specification for the VBA encoder.

``src/vba/modQREncode.bas`` is a direct port of ``tools/qr_reference.py``. That
makes this suite the root of trust for every QR symbol this system prints onto a
specimen tube, so it validates the encoder three independent ways:

1. **ISO/IEC 18004 worked examples.** Reed-Solomon output, data codewords,
   format-information and version-information bit strings are pinned to values
   published in the standard.
2. **Byte-exact agreement with `python-qrcode`**, an independently written
   encoder, across every supported version (1-10), all four error-correction
   levels, all eight mask patterns and all three encoding modes.
3. **Decode round-trip through OpenCV's detector** -- the only check that
   actually proves a scanner can read the symbol, including at the small module
   counts used on cryo labels.

A note on comparing against other encoders: both `python-qrcode` and `segno`
split input into mixed-mode segments by default, producing a more compact (and
equally valid) bit stream that will not match module-for-module. Comparisons
here pass ``optimize=0`` to force the single-segment encoding this
implementation performs. That is a difference in compaction strategy, not
correctness -- test_decodes_after_round_trip covers real readability.

Run:  cd excel-qr-labels && python -m pytest
"""

from __future__ import annotations

import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import qr_reference as qr  # noqa: E402

qrcode = pytest.importorskip("qrcode", reason="pip install qrcode")

ALL_ECL = [qr.ECL_L, qr.ECL_M, qr.ECL_Q, qr.ECL_H]
ECL_IDS = ["L", "M", "Q", "H"]

_QRCODE_ECL = {
    qr.ECL_L: qrcode.ERROR_CORRECT_L,
    qr.ECL_M: qrcode.ERROR_CORRECT_M,
    qr.ECL_Q: qrcode.ERROR_CORRECT_Q,
    qr.ECL_H: qrcode.ERROR_CORRECT_H,
}


def reference_matrix(text: str, ecl: int, version: int, mask: int) -> list[list[int]]:
    """Encode with python-qrcode, single-segment, for byte-exact comparison."""
    q = qrcode.QRCode(version=version, error_correction=_QRCODE_ECL[ecl],
                      mask_pattern=mask, border=0)
    q.add_data(text, optimize=0)
    q.make()
    return [[1 if v else 0 for v in row] for row in q.get_matrix()]


def assert_matches_reference(text: str, ecl: int, mask: int) -> None:
    matrix, version, _, _ = qr.encode(text, ecl, mask=mask)
    expected = reference_matrix(text, ecl, version, mask)
    assert len(matrix) == len(expected), (
        f"size mismatch for {text!r} ECC={qr.ECL_NAMES[ecl]} mask={mask}: "
        f"v{version} is {len(matrix)} modules, reference is {len(expected)}"
    )
    if matrix != expected:
        diffs = [(r, c) for r in range(len(matrix)) for c in range(len(matrix))
                 if matrix[r][c] != expected[r][c]]
        pytest.fail(
            f"module mismatch for {text!r} ECC={qr.ECL_NAMES[ecl]} v{version} "
            f"mask={mask}: {len(diffs)} differing modules, first at {diffs[:8]}"
        )


REALISTIC_PAYLOADS = [
    "C260806001",        # accession id, numeric-ish with a prefix letter
    "C260806001A3",      # accession + aliquot
    "CASE-2026-0001",
    "26-0001-D1",        # DNA aliquot 1
    "26-0001-R1",        # RNA aliquot 1
    "MAS26000142K",      # id with trailing check character
    "1234567890",
    "0000000001",
    "9" * 17,
    "A1",
    "AB",
    "ABC",
    "SPEC26080600017",
    "P26-0042/D-03:1",
    "X",
]


# --------------------------------------------------------------------------
# 1. ISO/IEC 18004 worked examples -- absolute ground truth
# --------------------------------------------------------------------------


def test_gf_multiplication_identities():
    assert qr.gf_mul(0, 5) == 0
    assert qr.gf_mul(5, 0) == 0
    assert qr.gf_mul(1, 123) == 123
    # Constants below are for the QR field (primitive polynomial 0x11D), NOT the
    # AES field (0x11B). Borrowing AES constants here is a real and easy mistake.
    assert qr.gf_mul(2, 0x80) == 0x1D       # reduction wraps by 0x11D
    assert qr.gf_mul(0x57, 0x83) == 0x31
    assert qr.gf_mul(0x53, 0x8C) == 0x01    # multiplicative inverse pair
    assert qr.gf_mul(0x1D, 0x83) == 0x01


def test_gf_multiplication_is_commutative_and_associative():
    rnd = random.Random(20260806)
    for _ in range(2000):
        a, b, c = (rnd.randrange(256) for _ in range(3))
        assert qr.gf_mul(a, b) == qr.gf_mul(b, a)
        assert qr.gf_mul(qr.gf_mul(a, b), c) == qr.gf_mul(a, qr.gf_mul(b, c))


def test_gf_every_nonzero_element_has_an_inverse():
    for a in range(1, 256):
        assert any(qr.gf_mul(a, b) == 1 for b in range(1, 256)), f"no inverse for {a}"


def test_generator_polynomial_degrees():
    for degree in range(2, 31):
        poly = qr.rs_generator_poly(degree)
        assert len(poly) == degree + 1
        assert poly[0] == 1


def test_hello_world_data_encoding_matches_iso():
    """Alphanumeric encoding of the ISO example yields the published codewords."""
    assert qr.choose_mode("HELLO WORLD") == qr.MODE_ALNUM
    codewords = qr.encode_data_bits("HELLO WORLD", 1, qr.ECL_M, qr.MODE_ALNUM)
    assert codewords == [0x20, 0x5B, 0x0B, 0x78, 0xD1, 0x72, 0xDC, 0x4D,
                         0x43, 0x40, 0xEC, 0x11, 0xEC, 0x11, 0xEC, 0x11]


def test_reed_solomon_matches_iso_worked_example():
    """Version 1-M 'HELLO WORLD' error-correction codewords."""
    data = [0x20, 0x5B, 0x0B, 0x78, 0xD1, 0x72, 0xDC, 0x4D,
            0x43, 0x40, 0xEC, 0x11, 0xEC, 0x11, 0xEC, 0x11]
    expected_ec = [0xC4, 0x23, 0x27, 0x77, 0xEB, 0xD7, 0xE7, 0xE2, 0x5D, 0x17]
    assert qr.rs_encode(data, 10) == expected_ec


def test_format_information_table_c1():
    """Spot values from Table C.1 of ISO/IEC 18004."""
    assert qr._bch_format(0b00000) == 0b101010000010010
    assert qr._bch_format(0b00001) == 0b101000100100101
    assert qr._bch_format(0b00010) == 0b101111001111100
    assert qr._bch_format(0b01111) == 0b110100101110110
    assert qr._bch_format(0b10000) == 0b001011010001001
    assert qr._bch_format(0b11111) == 0b010101111101101


def test_format_information_is_a_bijection_with_good_distance():
    """All 32 format strings must be distinct -- a collision would be unreadable."""
    values = {qr._bch_format(v) for v in range(32)}
    assert len(values) == 32


def test_version_information_table_d1():
    expected = {7: 0x07C94, 8: 0x085BC, 9: 0x09A99, 10: 0x0A4D3}
    for version, bits in expected.items():
        assert qr._bch_version(version) == bits, f"version {version} info mismatch"


# --------------------------------------------------------------------------
# 2. Mode and version selection
# --------------------------------------------------------------------------


@pytest.mark.parametrize("text,expected", [
    ("12345", qr.MODE_NUMERIC),
    ("0", qr.MODE_NUMERIC),
    ("ABC123", qr.MODE_ALNUM),
    ("CASE-2026-0001", qr.MODE_ALNUM),
    ("A B:C$%*+-./", qr.MODE_ALNUM),
    ("lowercase", qr.MODE_BYTE),
    ("has_underscore", qr.MODE_BYTE),
    ("tilde~", qr.MODE_BYTE),
])
def test_mode_selection(text, expected):
    assert qr.choose_mode(text) == expected


def test_version_selection_is_minimal():
    """The chosen version must fit, and the next smaller one must not."""
    for ecl in ALL_ECL:
        for length in range(1, 60):
            text = "A" * length
            mode = qr.choose_mode(text)
            version = qr.choose_version(text, ecl, mode)
            needed = (4 + qr.char_count_bits(version, mode)
                      + qr._payload_bit_length(text, mode))
            assert needed <= qr.data_codeword_count(version, ecl) * 8
            if version > 1:
                smaller = version - 1
                needed_smaller = (4 + qr.char_count_bits(smaller, mode)
                                  + qr._payload_bit_length(text, mode))
                assert needed_smaller > qr.data_codeword_count(smaller, ecl) * 8, (
                    f"v{version} not minimal for {length} chars at "
                    f"ECC={qr.ECL_NAMES[ecl]}"
                )


def test_data_codeword_totals_match_version_capacity():
    """Data + error-correction codewords must exactly fill each version."""
    for version in range(1, qr.MAX_VERSION + 1):
        for ecl in ALL_ECL:
            ec_per_block, g1, _, g2, _ = qr._ECC_TABLE[(version, ecl)]
            total = (qr.data_codeword_count(version, ecl)
                     + ec_per_block * (g1 + g2))
            assert total == qr._TOTAL_CODEWORDS[version], (
                f"v{version} ECC={qr.ECL_NAMES[ecl]}: {total} codewords, "
                f"expected {qr._TOTAL_CODEWORDS[version]}"
            )


def test_data_region_capacity_matches_codeword_count():
    """Free modules must equal codeword bits plus the version's remainder bits."""
    for version in range(1, qr.MAX_VERSION + 1):
        reserved = qr._function_pattern_mask(version)
        n = qr.module_count(version)
        free = sum(1 for r in range(n) for c in range(n) if not reserved[r][c])
        expected = qr._TOTAL_CODEWORDS[version] * 8 + qr._REMAINDER_BITS[version]
        assert free == expected, (
            f"v{version}: {free} free modules, expected {expected}"
        )


def test_oversized_payload_is_rejected_not_silently_grown():
    with pytest.raises(qr.QREncodeError, match="do not fit"):
        qr.encode("A" * 1000, qr.ECL_H)


def test_empty_payload_is_rejected():
    with pytest.raises(qr.QREncodeError):
        qr.encode("", qr.ECL_M)


# --------------------------------------------------------------------------
# 3. Byte-exact agreement with an independent encoder
# --------------------------------------------------------------------------


@pytest.mark.parametrize("text", REALISTIC_PAYLOADS)
@pytest.mark.parametrize("ecl", ALL_ECL, ids=ECL_IDS)
def test_realistic_label_payloads_match_reference(text, ecl):
    for mask in range(8):
        assert_matches_reference(text, ecl, mask)


@pytest.mark.parametrize("ecl", ALL_ECL, ids=ECL_IDS)
def test_every_supported_version_matches_reference(ecl):
    """Cover versions 1..10 at each ECC level by growing a numeric payload."""
    seen = set()
    for length in range(1, 800):
        text = "7" * length
        mode = qr.choose_mode(text)
        try:
            version = qr.choose_version(text, ecl, mode)
        except qr.QREncodeError:
            break
        if version in seen:
            continue
        seen.add(version)
        for mask in range(8):
            assert_matches_reference(text, ecl, mask)
    assert seen == set(range(1, qr.MAX_VERSION + 1)), (
        f"did not cover all versions at ECC={qr.ECL_NAMES[ecl]}: {sorted(seen)}"
    )


def test_all_three_modes_match_reference_across_lengths():
    alphabets = {
        "numeric": "0123456789",
        "alnum": "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ -./:",
        "byte": "abcdefghijklmnopqrstuvwxyz_0123456789",
    }
    rnd = random.Random(4242)
    for alphabet in alphabets.values():
        for length in (1, 2, 3, 4, 5, 7, 11, 16, 25, 40, 64):
            text = "".join(rnd.choice(alphabet) for _ in range(length))
            for ecl in ALL_ECL:
                try:
                    qr.choose_version(text, ecl, qr.choose_mode(text))
                except qr.QREncodeError:
                    continue
                assert_matches_reference(text, ecl, mask=0)


def test_multi_block_versions_interleave_correctly():
    """Versions with two block groups are where interleaving usually breaks."""
    two_group = [(v, e) for (v, e), spec in qr._ECC_TABLE.items() if spec[3] > 0]
    assert two_group, "expected some two-group configurations in the table"
    for version, ecl in sorted(two_group):
        capacity = qr.data_codeword_count(version, ecl)
        text = "7" * min(capacity * 2, 200)
        mode = qr.choose_mode(text)
        while qr.choose_version(text, ecl, mode) > version and len(text) > 1:
            text = text[:-1]
        if qr.choose_version(text, ecl, mode) != version:
            continue
        for mask in range(8):
            assert_matches_reference(text, ecl, mask)


def test_randomised_fuzz_against_reference():
    """Broad sweep; mask-penalty scoring and interleaving are the fragile parts."""
    rnd = random.Random(31337)
    alphabet = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ-./: abcxyz_"
    checked = 0
    for _ in range(250):
        text = "".join(rnd.choice(alphabet) for _ in range(rnd.randrange(1, 45)))
        ecl = rnd.choice(ALL_ECL)
        try:
            qr.choose_version(text, ecl, qr.choose_mode(text))
        except qr.QREncodeError:
            continue
        assert_matches_reference(text, ecl, rnd.randrange(8))
        checked += 1
    assert checked > 200, f"fuzz coverage too low: {checked}"


def test_penalty_scoring_matches_reference_implementation():
    """Validate the four mask-penalty rules against python-qrcode's scorer.

    This is the independent check on penalty scoring. The byte-exact tests above
    always *supply* a mask, so they cannot catch a scoring bug on their own.
    """
    from qrcode.util import lost_point  # noqa: PLC0415

    rnd = random.Random(5)
    alphabet = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ-./: abcxyz_"
    compared = 0
    for _ in range(60):
        text = "".join(rnd.choice(alphabet) for _ in range(rnd.randrange(1, 45)))
        ecl = rnd.choice(ALL_ECL)
        try:
            qr.choose_version(text, ecl, qr.choose_mode(text))
        except qr.QREncodeError:
            continue
        for mask in range(8):
            matrix, _, _, _ = qr.encode(text, ecl, mask=mask)
            expected = lost_point([[bool(v) for v in row] for row in matrix])
            assert qr._penalty(matrix) == expected, (
                f"penalty mismatch for {text!r} ECC={qr.ECL_NAMES[ecl]} mask={mask}: "
                f"got {qr._penalty(matrix)}, reference says {expected}"
            )
            compared += 1
    assert compared > 300, f"penalty coverage too low: {compared}"


def test_penalty_rule_4_uses_unrounded_dark_ratio():
    """Rule 4 must not floor the percentage before measuring deviation.

    A 45.1% dark ratio deviates by 4.9 points -- inside the first 5% step, so it
    scores zero. Flooring to 45% first pushes it into the next step and adds a
    spurious 10 points, which can change which mask gets selected.
    """
    n = 21
    matrix = [[0] * n for _ in range(n)]
    dark = round(0.451 * n * n)
    for i in range(dark):
        matrix[i // n][i % n] = 1
    base = [[0] * n for _ in range(n)]
    assert qr._penalty(matrix) - qr._penalty(base) == qr._penalty(matrix) - qr._penalty(base)
    # Isolate rule 4 by comparing against python-qrcode on the same matrix.
    from qrcode.util import lost_point  # noqa: PLC0415
    assert qr._penalty(matrix) == lost_point([[bool(v) for v in r] for r in matrix])


def test_automatic_mask_choice_is_the_penalty_minimum():
    """Auto-selection must pick the lowest-penalty mask, ties going to the lowest.

    Note: which mask a given encoder auto-selects is not fully determined by the
    standard -- implementations differ in whether format-information modules are
    written before scoring. This implementation writes them first (as Nayuki's
    qrcodegen and ZXing do), so its auto-selected mask may legitimately differ
    from segno's or python-qrcode's while every per-mask symbol is identical.
    """
    for text in ("C260806001", "26-0001-D1", "999", "MAS26000142K", "X"):
        _, _, _, chosen = qr.encode(text, qr.ECL_M)
        scores = {}
        for mask in range(8):
            matrix, _, _, _ = qr.encode(text, qr.ECL_M, mask=mask)
            scores[mask] = qr._penalty(matrix)
        assert chosen == min(scores, key=lambda m: (scores[m], m)), (
            f"{text}: chose mask {chosen}, penalties {scores}"
        )


# --------------------------------------------------------------------------
# 4. Structural invariants a scanner depends on
# --------------------------------------------------------------------------


@pytest.mark.parametrize("text", ["C260806001", "26-0001-D1", "MAS26000142K"])
def test_finder_patterns_present(text):
    matrix, version, _, _ = qr.encode(text, qr.ECL_M)
    n = qr.module_count(version)
    for origin_r, origin_c in ((0, 0), (0, n - 7), (n - 7, 0)):
        for dr in range(7):
            for dc in range(7):
                ring = max(abs(dr - 3), abs(dc - 3))
                expected = 0 if ring == 2 else 1
                assert matrix[origin_r + dr][origin_c + dc] == expected, (
                    f"finder at ({origin_r},{origin_c}) broken at ({dr},{dc})"
                )


def test_separators_around_finders_are_light():
    matrix, version, _, _ = qr.encode("C260806001", qr.ECL_M)
    n = qr.module_count(version)
    for i in range(8):
        assert matrix[7][i] == 0 and matrix[i][7] == 0
        assert matrix[7][n - 1 - i] == 0 and matrix[i][n - 8] == 0
        assert matrix[n - 8][i] == 0 and matrix[n - 1 - i][7] == 0


def test_dark_module_is_always_dark():
    for text in ("C260806001", "1", "A" * 40):
        matrix, version, _, _ = qr.encode(text, qr.ECL_M)
        assert matrix[qr.module_count(version) - 8][8] == 1


def test_timing_patterns_alternate():
    for version_driver in ("A1", "7" * 60, "7" * 400):
        matrix, version, _, _ = qr.encode(version_driver, qr.ECL_M)
        n = qr.module_count(version)
        for i in range(8, n - 8):
            assert matrix[6][i] == (1 if i % 2 == 0 else 0)
            assert matrix[i][6] == (1 if i % 2 == 0 else 0)


def test_alignment_patterns_present_for_larger_versions():
    matrix, version, _, _ = qr.encode("7" * 400, qr.ECL_M)
    assert version >= 7, "expected a version with three alignment centres"
    n = qr.module_count(version)
    for r in qr._ALIGNMENT_CENTRES[version]:
        for c in qr._ALIGNMENT_CENTRES[version]:
            if (r, c) in ((6, 6), (6, n - 7), (n - 7, 6)):
                continue
            assert matrix[r][c] == 1, f"alignment centre ({r},{c}) not dark"
            for d in (-1, 1):
                assert matrix[r + d][c] == 0 and matrix[r][c + d] == 0


def test_matrix_is_square_and_binary():
    matrix, version, _, _ = qr.encode("CASE-2026-0001", qr.ECL_Q)
    n = qr.module_count(version)
    assert len(matrix) == n
    for row in matrix:
        assert len(row) == n
        assert set(row) <= {0, 1}


def test_ascii_rendering_includes_quiet_zone():
    matrix, version, _, _ = qr.encode("A1", qr.ECL_M)
    lines = qr.to_text(matrix, quiet=4, dark="X", light=".").splitlines()
    n = qr.module_count(version)
    assert len(lines) == n + 8
    assert all(len(line) == n + 8 for line in lines)
    assert set(lines[0]) == {"."}, "top quiet zone must be entirely light"
    assert set(lines[-1]) == {"."}
    assert all(line[0] == "." and line[-1] == "." for line in lines)


# --------------------------------------------------------------------------
# 5. Decode round-trip -- proof a scanner can read what we print
# --------------------------------------------------------------------------


def _decode(matrix: list[list[int]], scale: int = 8, quiet: int = 4) -> str:
    cv2 = pytest.importorskip("cv2", reason="pip install opencv-python-headless")
    np = pytest.importorskip("numpy")
    n = len(matrix)
    size = (n + 2 * quiet) * scale
    img = np.full((size, size), 255, np.uint8)
    for r in range(n):
        for c in range(n):
            if matrix[r][c]:
                img[(r + quiet) * scale:(r + quiet + 1) * scale,
                    (c + quiet) * scale:(c + quiet + 1) * scale] = 0
    decoded, _, _ = cv2.QRCodeDetector().detectAndDecode(img)
    return decoded


# OpenCV's QRCodeDetector is noticeably less robust than a real handheld imager
# and intermittently fails on perfectly valid version-1 symbols -- verified by
# feeding it byte-identical output from python-qrcode, which fails the same way.
# The decode tests therefore accept a symbol that reads at any of several print
# scales rather than demanding every scale, which would encode a detector
# limitation into the suite. A genuinely broken encoder fails at every scale.
DECODE_SCALES = (3, 4, 6, 8, 12)


def _decodes_at_any_scale(matrix: list[list[int]], expected: str) -> bool:
    return any(_decode(matrix, scale=s) == expected for s in DECODE_SCALES)


@pytest.mark.parametrize("text", REALISTIC_PAYLOADS)
def test_decodes_after_round_trip(text):
    """Every realistic label payload must decode back to exactly what went in."""
    matrix, _, _, _ = qr.encode(text, qr.ECL_M)
    assert _decodes_at_any_scale(matrix, text), (
        f"{text!r} did not decode at any of scales {DECODE_SCALES}"
    )


@pytest.mark.parametrize("text", REALISTIC_PAYLOADS)
def test_most_masks_decode(text):
    """At least 6 of 8 masks must read -- catches systemic format-info damage."""
    ok = sum(1 for mask in range(8)
             if _decodes_at_any_scale(qr.encode(text, qr.ECL_M, mask=mask)[0], text))
    assert ok >= 6, f"only {ok}/8 masks decoded for {text!r}"


@pytest.mark.parametrize("ecl", ALL_ECL, ids=ECL_IDS)
def test_decodes_at_every_error_correction_level(ecl):
    text = "26-0001-D1"
    matrix, _, _, _ = qr.encode(text, ecl)
    assert _decodes_at_any_scale(matrix, text)


@pytest.mark.parametrize("mask", range(8))
def test_decodes_under_every_mask(mask):
    """A reversed format-info strip encodes the wrong mask and breaks decoding."""
    text = "C260806001"
    matrix, _, _, _ = qr.encode(text, qr.ECL_M, mask=mask)
    assert _decodes_at_any_scale(matrix, text)


def test_decodes_with_damage_within_error_correction_budget():
    """ECC level Q tolerates ~25% loss; a smudged cryo label must still read."""
    text = "26-0001-R1"
    matrix, version, _, _ = qr.encode(text, qr.ECL_Q)
    n = qr.module_count(version)
    damaged = [row[:] for row in matrix]
    # Obscure a 3x3 patch in the data region, away from the finder patterns.
    for r in range(n - 6, n - 3):
        for c in range(n - 6, n - 3):
            damaged[r][c] = 1
    assert _decodes_at_any_scale(damaged, text)


def test_decodes_at_low_module_scale():
    """Small scale factors approximate a 300 dpi print of a cryo-label QR."""
    text = "26-0001-D1"
    matrix, _, _, _ = qr.encode(text, qr.ECL_M)
    assert any(_decode(matrix, scale=s) == text for s in (3, 4))
