#!/usr/bin/env python3
"""Generate src/vba/modQRTables.bas from the validated reference encoder.

The ISO/IEC 18004 block-structure tables are long and entirely opaque -- a
single mistyped digit produces symbols that look right and scan wrong. Rather
than retyping them into VBA, they are emitted here from the same Python tables
that tests/test_qr_reference.py validates, so the VBA and the reference encoder
cannot drift apart.

Regenerate after any change to the reference tables:

    cd excel-qr-labels
    python -m pytest                     # reference must be green first
    python tools/make_vba_tables.py
    python tools/make_vba_vectors.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import qr_reference as qr

OUT = Path(__file__).resolve().parent.parent / "src" / "vba" / "modQRTables.bas"

HEADER = '''Attribute VB_Name = "modQRTables"
'==============================================================
' modQRTables
'
' GENERATED FILE -- DO NOT EDIT BY HAND.
' Produced by tools/make_vba_tables.py from tools/qr_reference.py.
'
' ISO/IEC 18004 block-structure tables for QR versions 1-{maxv}. Versions above
' {maxv} are deliberately unsupported: a specimen-label symbol must stay small
' enough that its modules survive a 300 dpi thermal print at cryo-label size
' (see docs/LABEL-GEOMETRY.md). Refusing to grow the symbol is a safety feature.
'==============================================================
Option Explicit

Public Const QR_MAX_VERSION As Long = {maxv}

Public Const ECL_L As Long = 0
Public Const ECL_M As Long = 1
Public Const ECL_Q As Long = 2
Public Const ECL_H As Long = 3
'''


def main() -> int:
    lines: list[str] = HEADER.format(maxv=qr.MAX_VERSION).split("\n")
    add = lines.append

    add("")
    add("' Total codewords (data + error correction) per version.")
    add("Public Function QRTotalCodewords(ByVal version As Long) As Long")
    add("    Select Case version")
    for v in range(1, qr.MAX_VERSION + 1):
        add(f"        Case {v}: QRTotalCodewords = {qr._TOTAL_CODEWORDS[v]}")
    add("        Case Else: Err.Raise 5, \"QRTotalCodewords\", "
        "\"unsupported version \" & version")
    add("    End Select")
    add("End Function")

    add("")
    add("' Number of remainder bits appended after the data region is filled.")
    add("Public Function QRRemainderBits(ByVal version As Long) As Long")
    add("    Select Case version")
    for v in range(1, qr.MAX_VERSION + 1):
        add(f"        Case {v}: QRRemainderBits = {qr._REMAINDER_BITS[v]}")
    add("        Case Else: Err.Raise 5, \"QRRemainderBits\", "
        "\"unsupported version \" & version")
    add("    End Select")
    add("End Function")

    add("")
    add("' Reed-Solomon block structure for a version and error-correction level.")
    add("'   ecPerBlock - error-correction codewords per block")
    add("'   g1Blocks   - blocks in group 1, each holding g1Data data codewords")
    add("'   g2Blocks   - blocks in group 2 (0 when the version has one group),")
    add("'                each holding g2Data data codewords")
    add("Public Sub QRGetEccSpec(ByVal version As Long, ByVal ecl As Long, _")
    add("                        ByRef ecPerBlock As Long, _")
    add("                        ByRef g1Blocks As Long, ByRef g1Data As Long, _")
    add("                        ByRef g2Blocks As Long, ByRef g2Data As Long)")
    add("    Select Case version * 4 + ecl")
    for v in range(1, qr.MAX_VERSION + 1):
        for ecl in (qr.ECL_L, qr.ECL_M, qr.ECL_Q, qr.ECL_H):
            ec, g1, g1d, g2, g2d = qr._ECC_TABLE[(v, ecl)]
            add(f"        Case {v * 4 + ecl}:  ' v{v}-{qr.ECL_NAMES[ecl]}")
            add(f"            ecPerBlock = {ec}: g1Blocks = {g1}: g1Data = {g1d}: "
                f"g2Blocks = {g2}: g2Data = {g2d}")
    add("        Case Else")
    add("            Err.Raise 5, \"QRGetEccSpec\", \"unsupported version/ECC \" & _")
    add("                version & \"/\" & ecl")
    add("    End Select")
    add("End Sub")

    add("")
    add("' Data codewords available at a version and error-correction level.")
    add("Public Function QRDataCodewords(ByVal version As Long, _")
    add("                                ByVal ecl As Long) As Long")
    add("    Dim ecPerBlock As Long, g1Blocks As Long, g1Data As Long")
    add("    Dim g2Blocks As Long, g2Data As Long")
    add("    QRGetEccSpec version, ecl, ecPerBlock, g1Blocks, g1Data, g2Blocks, g2Data")
    add("    QRDataCodewords = g1Blocks * g1Data + g2Blocks * g2Data")
    add("End Function")

    add("")
    add("' Alignment-pattern centre coordinates, returned as a 0-based Long array.")
    add("' Version 1 has no alignment patterns and returns an empty array, flagged")
    add("' by count = 0.")
    add("Public Sub QRAlignmentCentres(ByVal version As Long, _")
    add("                              ByRef centres() As Long, ByRef count As Long)")
    add("    Select Case version")
    for v in range(1, qr.MAX_VERSION + 1):
        cs = qr._ALIGNMENT_CENTRES[v]
        add(f"        Case {v}")
        if not cs:
            add("            count = 0")
            add("            ReDim centres(0 To 0)")
        else:
            add(f"            count = {len(cs)}")
            add(f"            ReDim centres(0 To {len(cs) - 1})")
            for i, c in enumerate(cs):
                add(f"            centres({i}) = {c}")
    add("        Case Else")
    add("            Err.Raise 5, \"QRAlignmentCentres\", "
        "\"unsupported version \" & version")
    add("    End Select")
    add("End Sub")

    add("")
    add("' Character-count indicator width in bits, by version group and mode.")
    add("' mode: 1 = numeric, 2 = alphanumeric, 4 = byte.")
    add("Public Function QRCharCountBits(ByVal version As Long, _")
    add("                                ByVal mode As Long) As Long")
    add("    If version <= 9 Then")
    add("        Select Case mode")
    add("            Case 1: QRCharCountBits = 10")
    add("            Case 2: QRCharCountBits = 9")
    add("            Case 4: QRCharCountBits = 8")
    add("            Case Else: Err.Raise 5, \"QRCharCountBits\", \"bad mode\"")
    add("        End Select")
    add("    Else")
    add("        ' Versions 10-26.")
    add("        Select Case mode")
    add("            Case 1: QRCharCountBits = 12")
    add("            Case 2: QRCharCountBits = 11")
    add("            Case 4: QRCharCountBits = 16")
    add("            Case Else: Err.Raise 5, \"QRCharCountBits\", \"bad mode\"")
    add("        End Select")
    add("    End If")
    add("End Function")

    add("")
    add("' Format-information ECC level bits (not the same as the ECL_* ordering).")
    add("Public Function QREclFormatBits(ByVal ecl As Long) As Long")
    add("    Select Case ecl")
    for ecl in (qr.ECL_L, qr.ECL_M, qr.ECL_Q, qr.ECL_H):
        add(f"        Case {ecl}: QREclFormatBits = "
            f"{qr._ECL_FORMAT_BITS[ecl]}  ' {qr.ECL_NAMES[ecl]}")
    add("        Case Else: Err.Raise 5, \"QREclFormatBits\", \"bad ECC level\"")
    add("    End Select")
    add("End Function")

    add("")
    add("' Single-character name for an error-correction level.")
    add("Public Function QREclName(ByVal ecl As Long) As String")
    add("    Select Case ecl")
    for ecl in (qr.ECL_L, qr.ECL_M, qr.ECL_Q, qr.ECL_H):
        add(f"        Case {ecl}: QREclName = \"{qr.ECL_NAMES[ecl]}\"")
    add("        Case Else: QREclName = \"?\"")
    add("    End Select")
    add("End Function")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\r\n".join(lines) + "\r\n", encoding="ascii")
    print(f"wrote {OUT}")
    print(f"  versions 1-{qr.MAX_VERSION}, {len(qr._ECC_TABLE)} block-structure entries")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
