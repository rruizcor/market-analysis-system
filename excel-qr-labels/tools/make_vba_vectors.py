#!/usr/bin/env python3
"""Generate src/vba/modQRVectors.bas from the validated reference encoder.

The VBA encoder in src/vba/modQREncode.bas is a port of tools/qr_reference.py.
This script freezes the reference encoder's output into a VBA module so that
modSelfTest.RunAllSelfTests can verify the port *inside Excel*, on the machine
that will actually print labels, without needing Python there.

Regenerate after any change to the reference encoder:

    cd excel-qr-labels
    python -m pytest              # the reference must be green first
    python tools/make_vba_vectors.py

Vectors are chosen to exercise the structural edge cases that a hand port is
most likely to get wrong:
  * all three encoding modes (numeric, alphanumeric, byte)
  * all four error-correction levels
  * single-block, multi-block and two-group Reed-Solomon layouts
  * versions with and without alignment patterns
  * versions 7+, which additionally carry version-information modules
  * every mask pattern
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import payload_reference as pr
import qr_reference as qr

OUT = Path(__file__).resolve().parent.parent / "src" / "vba" / "modQRVectors.bas"

# (payload, ecl, explicit_mask or None) -- None means "use automatic selection",
# which also pins the mask-penalty scoring.
CASES: list[tuple[str, int, int | None]] = [
    # ISO/IEC 18004 worked example.
    ("HELLO WORLD", qr.ECL_M, 0),
    # Realistic accession identifiers, automatic mask.
    ("C260806001", qr.ECL_M, None),
    ("26-0001-D1", qr.ECL_M, None),
    ("26-0001-R1", qr.ECL_Q, None),
    ("MAS26000142K", qr.ECL_L, None),
    ("CASE-2026-0001", qr.ECL_H, None),
    # Mode coverage.
    ("1234567890", qr.ECL_M, 1),          # numeric
    ("ABC123 -./:", qr.ECL_M, 2),         # alphanumeric, full charset
    ("aliquot_01", qr.ECL_M, 3),          # byte mode (lowercase + underscore)
    # Single character and minimum payload.
    ("X", qr.ECL_H, 4),
    # Multi-block Reed-Solomon (version 3-Q uses 2 equal blocks).
    ("7" * 60, qr.ECL_Q, 5),
    # Two block groups of unequal size (version 5-Q: 2x15 + 2x16 codewords).
    ("7" * 130, qr.ECL_Q, 6),
    # Version 7+: adds version-information modules, and 7-Q is also two-group.
    ("7" * 200, qr.ECL_Q, 7),
    ("7" * 280, qr.ECL_M, 0),
    # Largest supported version.
    ("7" * 500, qr.ECL_M, None),
    # Every mask pattern over one fixed payload.
    *[("SPECIMEN26", qr.ECL_M, m) for m in range(8)],
]


# Payload bodies whose expected check character is frozen into the VBA.
CHECK_CASES = [
    "26-0001",
    "26-0001-D1",
    "26-0001-R1",
    "26-0002-D1",
    "26-0010-D12",
    "C260806001",
    "MAS2600014",
    "SPEC26080601",
    "P26-0042-D03",
    "A1",
    "0",
    "Z",
    "000000",
    "ZZZZZZ",
    "26.0001.D1",
]


def vba_string_literal(text: str) -> str:
    """Render a VBA expression for `text`.

    Long runs of one character (the synthetic payloads used to reach high QR
    versions) are emitted as String$(n, "c") rather than a literal, which keeps
    generated lines readable and well inside VBA's 1023-character line limit.
    """
    if len(text) > 40 and len(set(text)) == 1:
        return f'String$({len(text)}, "{text[0]}")'
    return '"' + text.replace('"', '""') + '"'


def main() -> int:
    lines: list[str] = []
    add = lines.append

    add("Attribute VB_Name = \"modQRVectors\"")
    add("'==============================================================")
    add("' modQRVectors")
    add("'")
    add("' GENERATED FILE -- DO NOT EDIT BY HAND.")
    add("' Produced by tools/make_vba_vectors.py from tools/qr_reference.py,")
    add("' which is itself validated against ISO/IEC 18004 worked examples, an")
    add("' independent encoder and a decode round-trip (tests/test_qr_reference.py).")
    add("'")
    add("' These vectors let modSelfTest verify the VBA encoder on the machine that")
    add("' prints labels. A failing self-test means the encoder must not be used.")
    add("'==============================================================")
    add("Option Explicit")
    add("")
    add(f"Public Const VECTOR_COUNT As Long = {len(CASES)}")
    add("")
    add("' Returns vector metadata. Index is 1-based.")
    add("'   outPayload - text that was encoded")
    add("'   outEcl     - 0=L 1=M 2=Q 3=H")
    add("'   outMask     - expected mask pattern (0-7)")
    add("'   outVersion  - expected symbol version")
    add("'   outAutoMask - True if the mask was chosen automatically by penalty")
    add("'                 scoring, so the port's scoring is pinned too")
    add("Public Sub GetVector(ByVal index As Long, ByRef outPayload As String, _")
    add("                     ByRef outEcl As Long, ByRef outMask As Long, _")
    add("                     ByRef outVersion As Long, ByRef outAutoMask As Boolean)")
    add("    Select Case index")

    expected_rows: list[tuple[int, list[str]]] = []

    for i, (payload, ecl, mask) in enumerate(CASES, start=1):
        matrix, version, _, chosen_mask = qr.encode(payload, ecl, mask=mask)
        auto = "True" if mask is None else "False"
        add(f"    Case {i}")
        add(f"        outPayload = {vba_string_literal(payload)}")
        add(f"        outEcl = {ecl}: outMask = {chosen_mask}: "
            f"outVersion = {version}: outAutoMask = {auto}")
        rows = ["".join(str(v) for v in row) for row in matrix]
        expected_rows.append((i, rows))

    add("    Case Else")
    add("        Err.Raise 5, \"modQRVectors.GetVector\", \"vector index out of range\"")
    add("    End Select")
    add("End Sub")
    add("")
    add("' Returns the expected module rows for a vector as an array of strings of")
    add("' \"0\"/\"1\", one per row, top to bottom. No quiet zone is included.")
    add("Public Function GetVectorRows(ByVal index As Long) As String()")
    add("    Select Case index")

    for i, rows in expected_rows:
        add(f"    Case {i}")
        add(f"        GetVectorRows = SplitRows({_join_name(i)}())")

    add("    Case Else")
    add("        Err.Raise 5, \"modQRVectors.GetVectorRows\", "
        "\"vector index out of range\"")
    add("    End Select")
    add("End Function")
    add("")
    add("' Splits a pipe-delimited row string into a string array. Keeping the rows")
    add("' as one literal per vector avoids VBA's 24-line continuation limit and the")
    add("' 64 KB per-procedure ceiling that a large array initialiser would hit.")
    add("Private Function SplitRows(ByVal packed As String) As String()")
    add("    SplitRows = Split(packed, \"|\")")
    add("End Function")

    # Each vector's rows live in their own function returning one packed string.
    # VBA tolerates long string literals better when built by concatenation in
    # chunks, so emit an accumulator per vector.
    for i, rows in expected_rows:
        add("")
        add(f"Private Function {_join_name(i)}() As String")
        add("    Dim s As String")
        # Concatenate in chunks; one VBA statement per row keeps lines short.
        for row in rows:
            add(f"    s = s & \"{row}\" & \"|\"")
        add("    If Len(s) > 0 Then s = Left$(s, Len(s) - 1)")
        add(f"    {_join_name(i)} = s")
        add("End Function")

    # Check-character vectors, pinning the VBA MOD 37,36 implementation to the
    # reference. Property tests alone would not catch a divergence that is
    # self-consistent but disagrees with ISO/IEC 7064 -- which matters the moment
    # a LIMS or an instrument validates the same identifier.
    add("")
    add(f"Public Const CHECK_VECTOR_COUNT As Long = {len(CHECK_CASES)}")
    add("")
    add("' Expected ISO/IEC 7064 MOD 37,36 check character for a payload body.")
    add("Public Sub GetCheckVector(ByVal index As Long, _")
    add("                          ByRef outBody As String, _")
    add("                          ByRef outCheck As String)")
    add("    Select Case index")
    for i, body in enumerate(CHECK_CASES, start=1):
        add(f"    Case {i}")
        add(f'        outBody = "{body}": outCheck = "{pr.check_character(body)}"')
    add("    Case Else")
    add('        Err.Raise 5, "modQRVectors.GetCheckVector", _')
    add('            "vector index out of range"')
    add("    End Select")
    add("End Sub")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    # VBA source files are CRLF; keep it consistent so the VBE importer is happy.
    OUT.write_text("\r\n".join(lines) + "\r\n", encoding="ascii")

    total_modules = sum(len(rows) * len(rows[0]) for _, rows in expected_rows)
    print(f"wrote {OUT.relative_to(Path.cwd()) if OUT.is_relative_to(Path.cwd()) else OUT}")
    print(f"  {len(CASES)} QR vectors, {total_modules} expected modules")
    print(f"  {len(CHECK_CASES)} check-character vectors")
    for i, (payload, ecl, mask) in enumerate(CASES, start=1):
        _, version, _, chosen = qr.encode(payload, ecl, mask=mask)
        shown = payload if len(payload) <= 18 else payload[:15] + "..."
        print(f"  {i:2d}. {shown:<20} ECC={qr.ECL_NAMES[ecl]} v{version:<2} "
              f"mask={chosen}{' (auto)' if mask is None else ''}")
    return 0


def _join_name(index: int) -> str:
    return f"VectorRows{index:02d}"


if __name__ == "__main__":
    raise SystemExit(main())
