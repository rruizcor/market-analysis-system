"""Reference QR Code encoder -- the executable specification for the VBA port.

This module is a deliberately plain, line-by-line-portable implementation of
ISO/IEC 18004 QR Code encoding, restricted to versions 1-10. It exists for two
reasons:

1. It is validated against `segno` (a mature, independently written encoder) by
   ``tests/test_qr_reference.py``, so the algorithm here is known-correct.
2. ``src/vba/modQREncode.bas`` is a direct port of *this* file. The same test
   vectors that pin this implementation are embedded into the VBA self-test, so
   the in-Excel encoder is verified against the same ground truth.

Versions above 10 are intentionally unsupported: a specimen label QR must stay
in the version 1-4 range to remain scannable at cryo-label sizes (see
docs/LABEL-GEOMETRY.md). Refusing to silently grow the symbol is a safety
feature, not a limitation.

No network access, no third-party runtime dependencies. Pure stdlib.
"""

from __future__ import annotations

# --------------------------------------------------------------------------
# Static tables (ISO/IEC 18004). Versions 1-10 only.
# --------------------------------------------------------------------------

ECL_L, ECL_M, ECL_Q, ECL_H = 0, 1, 2, 3

ECL_NAMES = {ECL_L: "L", ECL_M: "M", ECL_Q: "Q", ECL_H: "H"}

# Format-information ECC level bit patterns, indexed by ECL_* above.
_ECL_FORMAT_BITS = {ECL_L: 0b01, ECL_M: 0b00, ECL_Q: 0b11, ECL_H: 0b10}

# Total codewords (data + error correction) per version.
_TOTAL_CODEWORDS = {
    1: 26, 2: 44, 3: 70, 4: 100, 5: 134,
    6: 172, 7: 196, 8: 242, 9: 292, 10: 346,
}

# (ec_codewords_per_block, g1_blocks, g1_data_codewords, g2_blocks, g2_data_codewords)
_ECC_TABLE = {
    (1, ECL_L): (7, 1, 19, 0, 0),
    (1, ECL_M): (10, 1, 16, 0, 0),
    (1, ECL_Q): (13, 1, 13, 0, 0),
    (1, ECL_H): (17, 1, 9, 0, 0),
    (2, ECL_L): (10, 1, 34, 0, 0),
    (2, ECL_M): (16, 1, 28, 0, 0),
    (2, ECL_Q): (22, 1, 22, 0, 0),
    (2, ECL_H): (28, 1, 16, 0, 0),
    (3, ECL_L): (15, 1, 55, 0, 0),
    (3, ECL_M): (26, 1, 44, 0, 0),
    (3, ECL_Q): (18, 2, 17, 0, 0),
    (3, ECL_H): (22, 2, 13, 0, 0),
    (4, ECL_L): (20, 1, 80, 0, 0),
    (4, ECL_M): (18, 2, 32, 0, 0),
    (4, ECL_Q): (26, 2, 24, 0, 0),
    (4, ECL_H): (16, 4, 9, 0, 0),
    (5, ECL_L): (26, 1, 108, 0, 0),
    (5, ECL_M): (24, 2, 43, 0, 0),
    (5, ECL_Q): (18, 2, 15, 2, 16),
    (5, ECL_H): (22, 2, 11, 2, 12),
    (6, ECL_L): (18, 2, 68, 0, 0),
    (6, ECL_M): (16, 4, 27, 0, 0),
    (6, ECL_Q): (24, 4, 19, 0, 0),
    (6, ECL_H): (28, 4, 15, 0, 0),
    (7, ECL_L): (20, 2, 78, 0, 0),
    (7, ECL_M): (18, 4, 31, 0, 0),
    (7, ECL_Q): (18, 2, 14, 4, 15),
    (7, ECL_H): (26, 4, 13, 1, 14),
    (8, ECL_L): (24, 2, 97, 0, 0),
    (8, ECL_M): (22, 2, 38, 2, 39),
    (8, ECL_Q): (22, 4, 18, 2, 19),
    (8, ECL_H): (26, 4, 14, 2, 15),
    (9, ECL_L): (30, 2, 116, 0, 0),
    (9, ECL_M): (22, 3, 36, 2, 37),
    (9, ECL_Q): (20, 4, 16, 4, 17),
    (9, ECL_H): (24, 4, 12, 4, 13),
    (10, ECL_L): (18, 2, 68, 2, 69),
    (10, ECL_M): (26, 4, 43, 1, 44),
    (10, ECL_Q): (24, 6, 19, 2, 20),
    (10, ECL_H): (28, 6, 15, 2, 16),
}

# Alignment pattern centre coordinates per version.
_ALIGNMENT_CENTRES = {
    1: [],
    2: [6, 18],
    3: [6, 22],
    4: [6, 26],
    5: [6, 30],
    6: [6, 34],
    7: [6, 22, 38],
    8: [6, 24, 42],
    9: [6, 26, 46],
    10: [6, 28, 50],
}

# Number of remainder (padding) bits after the data region is filled.
_REMAINDER_BITS = {1: 0, 2: 7, 3: 7, 4: 7, 5: 7, 6: 7, 7: 0, 8: 0, 9: 0, 10: 0}

MODE_NUMERIC, MODE_ALNUM, MODE_BYTE = 1, 2, 4

_MODE_INDICATOR = {MODE_NUMERIC: 0b0001, MODE_ALNUM: 0b0010, MODE_BYTE: 0b0100}

_ALNUM_CHARSET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ $%*+-./:"

MAX_VERSION = 10


class QREncodeError(ValueError):
    """Raised when the input cannot be encoded within the supported range."""


# --------------------------------------------------------------------------
# GF(256) arithmetic -- Reed-Solomon over the QR field (primitive poly 0x11D)
# --------------------------------------------------------------------------

_GF_EXP = [0] * 512
_GF_LOG = [0] * 256


def _init_gf() -> None:
    x = 1
    for i in range(255):
        _GF_EXP[i] = x
        _GF_LOG[x] = i
        x <<= 1
        if x & 0x100:
            x ^= 0x11D
    for i in range(255, 512):
        _GF_EXP[i] = _GF_EXP[i - 255]


_init_gf()


def gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def rs_generator_poly(degree: int) -> list[int]:
    """Generator polynomial coefficients, highest power first."""
    poly = [1]
    for i in range(degree):
        # Multiply poly by (x - alpha^i); in GF(2^8) subtraction is XOR.
        nxt = [0] * (len(poly) + 1)
        for j, c in enumerate(poly):
            nxt[j] ^= c
            nxt[j + 1] ^= gf_mul(c, _GF_EXP[i])
        poly = nxt
    return poly


def rs_encode(data: list[int], ec_count: int) -> list[int]:
    """Return the `ec_count` error-correction codewords for `data`."""
    gen = rs_generator_poly(ec_count)
    remainder = [0] * ec_count
    for byte in data:
        factor = byte ^ remainder[0]
        remainder = remainder[1:] + [0]
        if factor != 0:
            for i in range(ec_count):
                remainder[i] ^= gf_mul(gen[i + 1], factor)
    return remainder


# --------------------------------------------------------------------------
# Bit buffer
# --------------------------------------------------------------------------


class BitBuffer:
    def __init__(self) -> None:
        self.bits: list[int] = []

    def append(self, value: int, length: int) -> None:
        for i in range(length - 1, -1, -1):
            self.bits.append((value >> i) & 1)

    def __len__(self) -> int:
        return len(self.bits)

    def to_codewords(self) -> list[int]:
        assert len(self.bits) % 8 == 0
        out = []
        for i in range(0, len(self.bits), 8):
            byte = 0
            for b in self.bits[i:i + 8]:
                byte = (byte << 1) | b
            out.append(byte)
        return out


# --------------------------------------------------------------------------
# Mode / version selection
# --------------------------------------------------------------------------


def choose_mode(text: str) -> int:
    if text and all(c in "0123456789" for c in text):
        return MODE_NUMERIC
    if text and all(c in _ALNUM_CHARSET for c in text):
        return MODE_ALNUM
    return MODE_BYTE


def char_count_bits(version: int, mode: int) -> int:
    if version <= 9:
        return {MODE_NUMERIC: 10, MODE_ALNUM: 9, MODE_BYTE: 8}[mode]
    # Versions 10-26.
    return {MODE_NUMERIC: 12, MODE_ALNUM: 11, MODE_BYTE: 16}[mode]


def data_codeword_count(version: int, ecl: int) -> int:
    ec_per_block, g1, g1d, g2, g2d = _ECC_TABLE[(version, ecl)]
    return g1 * g1d + g2 * g2d


def _payload_bit_length(text: str, mode: int) -> int:
    if mode == MODE_NUMERIC:
        groups, rem = divmod(len(text), 3)
        bits = groups * 10
        if rem == 1:
            bits += 4
        elif rem == 2:
            bits += 7
        return bits
    if mode == MODE_ALNUM:
        pairs, rem = divmod(len(text), 2)
        return pairs * 11 + rem * 6
    return len(_to_bytes(text)) * 8


def _to_bytes(text: str) -> bytes:
    try:
        return text.encode("iso-8859-1")
    except UnicodeEncodeError:
        return text.encode("utf-8")


def _char_count_for_mode(text: str, mode: int) -> int:
    return len(_to_bytes(text)) if mode == MODE_BYTE else len(text)


def choose_version(text: str, ecl: int, mode: int, min_version: int = 1) -> int:
    for version in range(max(1, min_version), MAX_VERSION + 1):
        capacity_bits = data_codeword_count(version, ecl) * 8
        needed = 4 + char_count_bits(version, mode) + _payload_bit_length(text, mode)
        if needed <= capacity_bits:
            return version
    raise QREncodeError(
        f"{len(text)} characters do not fit in QR version {MAX_VERSION} at ECC level "
        f"{ECL_NAMES[ecl]}. Shorten the payload -- label QR symbols must stay small "
        f"enough to scan at cryo-label module sizes."
    )


# --------------------------------------------------------------------------
# Data encoding
# --------------------------------------------------------------------------


def encode_data_bits(text: str, version: int, ecl: int, mode: int) -> list[int]:
    buf = BitBuffer()
    buf.append(_MODE_INDICATOR[mode], 4)
    buf.append(_char_count_for_mode(text, mode), char_count_bits(version, mode))

    if mode == MODE_NUMERIC:
        for i in range(0, len(text) - len(text) % 3, 3):
            buf.append(int(text[i:i + 3]), 10)
        rem = len(text) % 3
        if rem == 1:
            buf.append(int(text[-1]), 4)
        elif rem == 2:
            buf.append(int(text[-2:]), 7)
    elif mode == MODE_ALNUM:
        for i in range(0, len(text) - len(text) % 2, 2):
            hi = _ALNUM_CHARSET.index(text[i])
            lo = _ALNUM_CHARSET.index(text[i + 1])
            buf.append(hi * 45 + lo, 11)
        if len(text) % 2:
            buf.append(_ALNUM_CHARSET.index(text[-1]), 6)
    else:
        for byte in _to_bytes(text):
            buf.append(byte, 8)

    capacity_bits = data_codeword_count(version, ecl) * 8

    # Terminator: up to four zero bits, truncated at capacity.
    buf.append(0, min(4, capacity_bits - len(buf)))
    # Pad to a byte boundary.
    if len(buf) % 8:
        buf.append(0, 8 - (len(buf) % 8))
    # Pad bytes alternate 0xEC / 0x11.
    pad = [0xEC, 0x11]
    idx = 0
    while len(buf) < capacity_bits:
        buf.append(pad[idx % 2], 8)
        idx += 1

    return buf.to_codewords()


def interleave(data_codewords: list[int], version: int, ecl: int) -> list[int]:
    ec_per_block, g1, g1d, g2, g2d = _ECC_TABLE[(version, ecl)]

    blocks: list[list[int]] = []
    pos = 0
    for _ in range(g1):
        blocks.append(data_codewords[pos:pos + g1d])
        pos += g1d
    for _ in range(g2):
        blocks.append(data_codewords[pos:pos + g2d])
        pos += g2d

    ec_blocks = [rs_encode(b, ec_per_block) for b in blocks]

    result: list[int] = []
    max_data = max(len(b) for b in blocks)
    for i in range(max_data):
        for b in blocks:
            if i < len(b):
                result.append(b[i])
    for i in range(ec_per_block):
        for b in ec_blocks:
            result.append(b[i])
    return result


# --------------------------------------------------------------------------
# Matrix construction
# --------------------------------------------------------------------------

# Module states in the working matrix.
_UNSET = -1


def module_count(version: int) -> int:
    return version * 4 + 17


def _new_matrix(version: int) -> list[list[int]]:
    n = module_count(version)
    return [[_UNSET] * n for _ in range(n)]


def _place_finder(matrix: list[list[int]], row: int, col: int) -> None:
    for dr in range(-1, 8):
        for dc in range(-1, 8):
            r, c = row + dr, col + dc
            if not (0 <= r < len(matrix) and 0 <= c < len(matrix)):
                continue
            # 7x7 finder: dark border ring, light ring, 3x3 dark core.
            inner = max(abs(dr - 3), abs(dc - 3))
            if -1 in (dr, dc) or 7 in (dr, dc):
                matrix[r][c] = 0  # separator
            else:
                matrix[r][c] = 1 if inner != 2 else 0


def _place_alignment(matrix: list[list[int]], version: int) -> None:
    centres = _ALIGNMENT_CENTRES[version]
    n = module_count(version)
    for r in centres:
        for c in centres:
            # Skip the three positions occupied by finder patterns.
            if (r, c) in ((6, 6), (6, n - 7), (n - 7, 6)):
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    ring = max(abs(dr), abs(dc))
                    matrix[r + dr][c + dc] = 1 if ring != 1 else 0


def _place_timing(matrix: list[list[int]], version: int) -> None:
    n = module_count(version)
    for i in range(8, n - 8):
        bit = 1 if i % 2 == 0 else 0
        if matrix[6][i] == _UNSET:
            matrix[6][i] = bit
        if matrix[i][6] == _UNSET:
            matrix[i][6] = bit


def _reserve_format_areas(matrix: list[list[int]], version: int) -> None:
    """Mark format/version-info modules as occupied with a placeholder."""
    n = module_count(version)
    # Dark module.
    matrix[n - 8][8] = 1
    for i in range(9):
        if matrix[8][i] == _UNSET:
            matrix[8][i] = 0
        if matrix[i][8] == _UNSET:
            matrix[i][8] = 0
    for i in range(8):
        if matrix[8][n - 1 - i] == _UNSET:
            matrix[8][n - 1 - i] = 0
        if matrix[n - 1 - i][8] == _UNSET:
            matrix[n - 1 - i][8] = 0
    if version >= 7:
        for i in range(6):
            for j in range(3):
                matrix[n - 11 + j][i] = 0
                matrix[i][n - 11 + j] = 0


def _function_pattern_mask(version: int) -> list[list[bool]]:
    """True where a module is reserved (function pattern), i.e. not data."""
    probe = _new_matrix(version)
    n = module_count(version)
    _place_finder(probe, 0, 0)
    _place_finder(probe, 0, n - 7)
    _place_finder(probe, n - 7, 0)
    _place_alignment(probe, version)
    _place_timing(probe, version)
    _reserve_format_areas(probe, version)
    return [[probe[r][c] != _UNSET for c in range(n)] for r in range(n)]


def _place_data(matrix: list[list[int]], version: int, codewords: list[int]) -> None:
    n = module_count(version)
    reserved = _function_pattern_mask(version)

    bits: list[int] = []
    for cw in codewords:
        for i in range(7, -1, -1):
            bits.append((cw >> i) & 1)
    bits.extend([0] * _REMAINDER_BITS[version])

    idx = 0
    col = n - 1
    upward = True
    while col > 0:
        if col == 6:  # skip the vertical timing column
            col -= 1
        rows = range(n - 1, -1, -1) if upward else range(n)
        for row in rows:
            for c in (col, col - 1):
                if reserved[row][c]:
                    continue
                matrix[row][c] = bits[idx] if idx < len(bits) else 0
                idx += 1
        col -= 2
        upward = not upward


def _mask_condition(mask: int, row: int, col: int) -> bool:
    if mask == 0:
        return (row + col) % 2 == 0
    if mask == 1:
        return row % 2 == 0
    if mask == 2:
        return col % 3 == 0
    if mask == 3:
        return (row + col) % 3 == 0
    if mask == 4:
        return (row // 2 + col // 3) % 2 == 0
    if mask == 5:
        return (row * col) % 2 + (row * col) % 3 == 0
    if mask == 6:
        return ((row * col) % 2 + (row * col) % 3) % 2 == 0
    if mask == 7:
        return ((row + col) % 2 + (row * col) % 3) % 2 == 0
    raise QREncodeError(f"invalid mask {mask}")


def _bch_format(value: int) -> int:
    """15-bit BCH format information for a 5-bit value."""
    d = value << 10
    while d.bit_length() - 1 >= 10:
        d ^= 0x537 << (d.bit_length() - 1 - 10)
    return ((value << 10) | d) ^ 0x5412


def _bch_version(version: int) -> int:
    """18-bit BCH version information for versions >= 7."""
    d = version << 12
    while d.bit_length() - 1 >= 12:
        d ^= 0x1F25 << (d.bit_length() - 1 - 12)
    return (version << 12) | d


def _apply_format_info(matrix: list[list[int]], version: int, ecl: int, mask: int) -> None:
    n = module_count(version)
    fmt = _bch_format((_ECL_FORMAT_BITS[ecl] << 3) | mask)

    # Copy 1: around the top-left finder.
    for i in range(6):
        matrix[8][i] = (fmt >> (14 - i)) & 1
    matrix[8][7] = (fmt >> 8) & 1
    matrix[8][8] = (fmt >> 7) & 1
    matrix[7][8] = (fmt >> 6) & 1
    # Bits 5..0 run upward from row 5 to row 0; row 6 is skipped because it
    # belongs to the vertical timing pattern.
    for i in range(6):
        matrix[i][8] = (fmt >> i) & 1

    # Copy 2: split between top-right and bottom-left.
    for i in range(8):
        matrix[8][n - 1 - i] = (fmt >> i) & 1
    # Bits 14..8 run upward from the bottom edge: bit 14 at row n-1, bit 8 at
    # row n-7. Reversing this pair of loops still yields a scannable-looking
    # symbol but encodes the wrong mask, so it is pinned by tests.
    for i in range(7):
        matrix[n - 1 - i][8] = (fmt >> (14 - i)) & 1
    matrix[n - 8][8] = 1  # dark module

    if version >= 7:
        ver = _bch_version(version)
        for i in range(18):
            bit = (ver >> i) & 1
            matrix[n - 11 + i % 3][i // 3] = bit
            matrix[i // 3][n - 11 + i % 3] = bit


def _penalty(matrix: list[list[int]]) -> int:
    n = len(matrix)
    score = 0

    # Rule 1: runs of 5 or more same-coloured modules in a row/column.
    for line in list(matrix) + [list(col) for col in zip(*matrix)]:
        run_colour, run_len = line[0], 1
        for cell in line[1:]:
            if cell == run_colour:
                run_len += 1
            else:
                if run_len >= 5:
                    score += 3 + (run_len - 5)
                run_colour, run_len = cell, 1
        if run_len >= 5:
            score += 3 + (run_len - 5)

    # Rule 2: 2x2 blocks of the same colour.
    for r in range(n - 1):
        for c in range(n - 1):
            v = matrix[r][c]
            if v == matrix[r][c + 1] == matrix[r + 1][c] == matrix[r + 1][c + 1]:
                score += 3

    # Rule 3: finder-like 1:1:3:1:1 patterns with 4-module light margin.
    p1 = [1, 0, 1, 1, 1, 0, 1, 0, 0, 0, 0]
    p2 = [0, 0, 0, 0, 1, 0, 1, 1, 1, 0, 1]
    for line in list(matrix) + [list(col) for col in zip(*matrix)]:
        for i in range(n - 10):
            window = list(line[i:i + 11])
            if window == p1 or window == p2:
                score += 40

    # Rule 4: deviation of the dark-module ratio from 50%, in 5% steps.
    # The deviation must be computed from the unrounded percentage: flooring the
    # percentage first shifts the step boundary for ratios below 50%.
    dark = sum(sum(row) for row in matrix)
    deviation = abs(dark * 100 * 2 - 50 * 2 * n * n)   # |pct-50| scaled by 2*n*n
    score += 10 * (deviation // (5 * 2 * n * n))

    return score


def encode(text: str, ecl: int = ECL_M, mask: int | None = None,
           min_version: int = 1) -> tuple[list[list[int]], int, int, int]:
    """Encode `text`; return (matrix, version, ecl, mask).

    `matrix[row][col]` is 1 for a dark module, 0 for light. The quiet zone is
    *not* included -- renderers must add it (4 modules, per spec).
    """
    if not text:
        raise QREncodeError("cannot encode an empty payload")
    mode = choose_mode(text)
    version = choose_version(text, ecl, mode, min_version)
    data = encode_data_bits(text, version, ecl, mode)
    codewords = interleave(data, version, ecl)

    n = module_count(version)
    reserved = _function_pattern_mask(version)

    best: tuple[int, int, list[list[int]]] | None = None
    candidates = range(8) if mask is None else [mask]
    for m in candidates:
        matrix = _new_matrix(version)
        _place_finder(matrix, 0, 0)
        _place_finder(matrix, 0, n - 7)
        _place_finder(matrix, n - 7, 0)
        _place_alignment(matrix, version)
        _place_timing(matrix, version)
        _reserve_format_areas(matrix, version)
        _place_data(matrix, version, codewords)
        for r in range(n):
            for c in range(n):
                if not reserved[r][c] and _mask_condition(m, r, c):
                    matrix[r][c] ^= 1
        _apply_format_info(matrix, version, ecl, m)
        score = _penalty(matrix)
        if best is None or score < best[0]:
            best = (score, m, matrix)

    assert best is not None
    return best[2], version, ecl, best[1]


def to_text(matrix: list[list[int]], quiet: int = 4,
            dark: str = "##", light: str = "  ") -> str:
    """ASCII art rendering, useful for eyeballing and for test fixtures."""
    n = len(matrix)
    lines = []
    for _ in range(quiet):
        lines.append(light * (n + 2 * quiet))
    for row in matrix:
        lines.append(light * quiet + "".join(dark if v else light for v in row)
                     + light * quiet)
    for _ in range(quiet):
        lines.append(light * (n + 2 * quiet))
    return "\n".join(lines)
