Attribute VB_Name = "modQRTables"
'==============================================================
' modQRTables
'
' GENERATED FILE -- DO NOT EDIT BY HAND.
' Produced by tools/make_vba_tables.py from tools/qr_reference.py.
'
' ISO/IEC 18004 block-structure tables for QR versions 1-10. Versions above
' 10 are deliberately unsupported: a specimen-label symbol must stay small
' enough that its modules survive a 300 dpi thermal print at cryo-label size
' (see docs/LABEL-GEOMETRY.md). Refusing to grow the symbol is a safety feature.
'==============================================================
Option Explicit

Public Const QR_MAX_VERSION As Long = 10

Public Const ECL_L As Long = 0
Public Const ECL_M As Long = 1
Public Const ECL_Q As Long = 2
Public Const ECL_H As Long = 3


' Total codewords (data + error correction) per version.
Public Function QRTotalCodewords(ByVal version As Long) As Long
    Select Case version
        Case 1: QRTotalCodewords = 26
        Case 2: QRTotalCodewords = 44
        Case 3: QRTotalCodewords = 70
        Case 4: QRTotalCodewords = 100
        Case 5: QRTotalCodewords = 134
        Case 6: QRTotalCodewords = 172
        Case 7: QRTotalCodewords = 196
        Case 8: QRTotalCodewords = 242
        Case 9: QRTotalCodewords = 292
        Case 10: QRTotalCodewords = 346
        Case Else: Err.Raise 5, "QRTotalCodewords", "unsupported version " & version
    End Select
End Function

' Number of remainder bits appended after the data region is filled.
Public Function QRRemainderBits(ByVal version As Long) As Long
    Select Case version
        Case 1: QRRemainderBits = 0
        Case 2: QRRemainderBits = 7
        Case 3: QRRemainderBits = 7
        Case 4: QRRemainderBits = 7
        Case 5: QRRemainderBits = 7
        Case 6: QRRemainderBits = 7
        Case 7: QRRemainderBits = 0
        Case 8: QRRemainderBits = 0
        Case 9: QRRemainderBits = 0
        Case 10: QRRemainderBits = 0
        Case Else: Err.Raise 5, "QRRemainderBits", "unsupported version " & version
    End Select
End Function

' Reed-Solomon block structure for a version and error-correction level.
'   ecPerBlock - error-correction codewords per block
'   g1Blocks   - blocks in group 1, each holding g1Data data codewords
'   g2Blocks   - blocks in group 2 (0 when the version has one group),
'                each holding g2Data data codewords
Public Sub QRGetEccSpec(ByVal version As Long, ByVal ecl As Long, _
                        ByRef ecPerBlock As Long, _
                        ByRef g1Blocks As Long, ByRef g1Data As Long, _
                        ByRef g2Blocks As Long, ByRef g2Data As Long)
    Select Case version * 4 + ecl
        Case 4:  ' v1-L
            ecPerBlock = 7: g1Blocks = 1: g1Data = 19: g2Blocks = 0: g2Data = 0
        Case 5:  ' v1-M
            ecPerBlock = 10: g1Blocks = 1: g1Data = 16: g2Blocks = 0: g2Data = 0
        Case 6:  ' v1-Q
            ecPerBlock = 13: g1Blocks = 1: g1Data = 13: g2Blocks = 0: g2Data = 0
        Case 7:  ' v1-H
            ecPerBlock = 17: g1Blocks = 1: g1Data = 9: g2Blocks = 0: g2Data = 0
        Case 8:  ' v2-L
            ecPerBlock = 10: g1Blocks = 1: g1Data = 34: g2Blocks = 0: g2Data = 0
        Case 9:  ' v2-M
            ecPerBlock = 16: g1Blocks = 1: g1Data = 28: g2Blocks = 0: g2Data = 0
        Case 10:  ' v2-Q
            ecPerBlock = 22: g1Blocks = 1: g1Data = 22: g2Blocks = 0: g2Data = 0
        Case 11:  ' v2-H
            ecPerBlock = 28: g1Blocks = 1: g1Data = 16: g2Blocks = 0: g2Data = 0
        Case 12:  ' v3-L
            ecPerBlock = 15: g1Blocks = 1: g1Data = 55: g2Blocks = 0: g2Data = 0
        Case 13:  ' v3-M
            ecPerBlock = 26: g1Blocks = 1: g1Data = 44: g2Blocks = 0: g2Data = 0
        Case 14:  ' v3-Q
            ecPerBlock = 18: g1Blocks = 2: g1Data = 17: g2Blocks = 0: g2Data = 0
        Case 15:  ' v3-H
            ecPerBlock = 22: g1Blocks = 2: g1Data = 13: g2Blocks = 0: g2Data = 0
        Case 16:  ' v4-L
            ecPerBlock = 20: g1Blocks = 1: g1Data = 80: g2Blocks = 0: g2Data = 0
        Case 17:  ' v4-M
            ecPerBlock = 18: g1Blocks = 2: g1Data = 32: g2Blocks = 0: g2Data = 0
        Case 18:  ' v4-Q
            ecPerBlock = 26: g1Blocks = 2: g1Data = 24: g2Blocks = 0: g2Data = 0
        Case 19:  ' v4-H
            ecPerBlock = 16: g1Blocks = 4: g1Data = 9: g2Blocks = 0: g2Data = 0
        Case 20:  ' v5-L
            ecPerBlock = 26: g1Blocks = 1: g1Data = 108: g2Blocks = 0: g2Data = 0
        Case 21:  ' v5-M
            ecPerBlock = 24: g1Blocks = 2: g1Data = 43: g2Blocks = 0: g2Data = 0
        Case 22:  ' v5-Q
            ecPerBlock = 18: g1Blocks = 2: g1Data = 15: g2Blocks = 2: g2Data = 16
        Case 23:  ' v5-H
            ecPerBlock = 22: g1Blocks = 2: g1Data = 11: g2Blocks = 2: g2Data = 12
        Case 24:  ' v6-L
            ecPerBlock = 18: g1Blocks = 2: g1Data = 68: g2Blocks = 0: g2Data = 0
        Case 25:  ' v6-M
            ecPerBlock = 16: g1Blocks = 4: g1Data = 27: g2Blocks = 0: g2Data = 0
        Case 26:  ' v6-Q
            ecPerBlock = 24: g1Blocks = 4: g1Data = 19: g2Blocks = 0: g2Data = 0
        Case 27:  ' v6-H
            ecPerBlock = 28: g1Blocks = 4: g1Data = 15: g2Blocks = 0: g2Data = 0
        Case 28:  ' v7-L
            ecPerBlock = 20: g1Blocks = 2: g1Data = 78: g2Blocks = 0: g2Data = 0
        Case 29:  ' v7-M
            ecPerBlock = 18: g1Blocks = 4: g1Data = 31: g2Blocks = 0: g2Data = 0
        Case 30:  ' v7-Q
            ecPerBlock = 18: g1Blocks = 2: g1Data = 14: g2Blocks = 4: g2Data = 15
        Case 31:  ' v7-H
            ecPerBlock = 26: g1Blocks = 4: g1Data = 13: g2Blocks = 1: g2Data = 14
        Case 32:  ' v8-L
            ecPerBlock = 24: g1Blocks = 2: g1Data = 97: g2Blocks = 0: g2Data = 0
        Case 33:  ' v8-M
            ecPerBlock = 22: g1Blocks = 2: g1Data = 38: g2Blocks = 2: g2Data = 39
        Case 34:  ' v8-Q
            ecPerBlock = 22: g1Blocks = 4: g1Data = 18: g2Blocks = 2: g2Data = 19
        Case 35:  ' v8-H
            ecPerBlock = 26: g1Blocks = 4: g1Data = 14: g2Blocks = 2: g2Data = 15
        Case 36:  ' v9-L
            ecPerBlock = 30: g1Blocks = 2: g1Data = 116: g2Blocks = 0: g2Data = 0
        Case 37:  ' v9-M
            ecPerBlock = 22: g1Blocks = 3: g1Data = 36: g2Blocks = 2: g2Data = 37
        Case 38:  ' v9-Q
            ecPerBlock = 20: g1Blocks = 4: g1Data = 16: g2Blocks = 4: g2Data = 17
        Case 39:  ' v9-H
            ecPerBlock = 24: g1Blocks = 4: g1Data = 12: g2Blocks = 4: g2Data = 13
        Case 40:  ' v10-L
            ecPerBlock = 18: g1Blocks = 2: g1Data = 68: g2Blocks = 2: g2Data = 69
        Case 41:  ' v10-M
            ecPerBlock = 26: g1Blocks = 4: g1Data = 43: g2Blocks = 1: g2Data = 44
        Case 42:  ' v10-Q
            ecPerBlock = 24: g1Blocks = 6: g1Data = 19: g2Blocks = 2: g2Data = 20
        Case 43:  ' v10-H
            ecPerBlock = 28: g1Blocks = 6: g1Data = 15: g2Blocks = 2: g2Data = 16
        Case Else
            Err.Raise 5, "QRGetEccSpec", "unsupported version/ECC " & _
                version & "/" & ecl
    End Select
End Sub

' Data codewords available at a version and error-correction level.
Public Function QRDataCodewords(ByVal version As Long, _
                                ByVal ecl As Long) As Long
    Dim ecPerBlock As Long, g1Blocks As Long, g1Data As Long
    Dim g2Blocks As Long, g2Data As Long
    QRGetEccSpec version, ecl, ecPerBlock, g1Blocks, g1Data, g2Blocks, g2Data
    QRDataCodewords = g1Blocks * g1Data + g2Blocks * g2Data
End Function

' Alignment-pattern centre coordinates, returned as a 0-based Long array.
' Version 1 has no alignment patterns and returns an empty array, flagged
' by count = 0.
Public Sub QRAlignmentCentres(ByVal version As Long, _
                              ByRef centres() As Long, ByRef count As Long)
    Select Case version
        Case 1
            count = 0
            ReDim centres(0 To 0)
        Case 2
            count = 2
            ReDim centres(0 To 1)
            centres(0) = 6
            centres(1) = 18
        Case 3
            count = 2
            ReDim centres(0 To 1)
            centres(0) = 6
            centres(1) = 22
        Case 4
            count = 2
            ReDim centres(0 To 1)
            centres(0) = 6
            centres(1) = 26
        Case 5
            count = 2
            ReDim centres(0 To 1)
            centres(0) = 6
            centres(1) = 30
        Case 6
            count = 2
            ReDim centres(0 To 1)
            centres(0) = 6
            centres(1) = 34
        Case 7
            count = 3
            ReDim centres(0 To 2)
            centres(0) = 6
            centres(1) = 22
            centres(2) = 38
        Case 8
            count = 3
            ReDim centres(0 To 2)
            centres(0) = 6
            centres(1) = 24
            centres(2) = 42
        Case 9
            count = 3
            ReDim centres(0 To 2)
            centres(0) = 6
            centres(1) = 26
            centres(2) = 46
        Case 10
            count = 3
            ReDim centres(0 To 2)
            centres(0) = 6
            centres(1) = 28
            centres(2) = 50
        Case Else
            Err.Raise 5, "QRAlignmentCentres", "unsupported version " & version
    End Select
End Sub

' Character-count indicator width in bits, by version group and mode.
' mode: 1 = numeric, 2 = alphanumeric, 4 = byte.
Public Function QRCharCountBits(ByVal version As Long, _
                                ByVal mode As Long) As Long
    If version <= 9 Then
        Select Case mode
            Case 1: QRCharCountBits = 10
            Case 2: QRCharCountBits = 9
            Case 4: QRCharCountBits = 8
            Case Else: Err.Raise 5, "QRCharCountBits", "bad mode"
        End Select
    Else
        ' Versions 10-26.
        Select Case mode
            Case 1: QRCharCountBits = 12
            Case 2: QRCharCountBits = 11
            Case 4: QRCharCountBits = 16
            Case Else: Err.Raise 5, "QRCharCountBits", "bad mode"
        End Select
    End If
End Function

' Format-information ECC level bits (not the same as the ECL_* ordering).
Public Function QREclFormatBits(ByVal ecl As Long) As Long
    Select Case ecl
        Case 0: QREclFormatBits = 1  ' L
        Case 1: QREclFormatBits = 0  ' M
        Case 2: QREclFormatBits = 3  ' Q
        Case 3: QREclFormatBits = 2  ' H
        Case Else: Err.Raise 5, "QREclFormatBits", "bad ECC level"
    End Select
End Function

' Single-character name for an error-correction level.
Public Function QREclName(ByVal ecl As Long) As String
    Select Case ecl
        Case 0: QREclName = "L"
        Case 1: QREclName = "M"
        Case 2: QREclName = "Q"
        Case 3: QREclName = "H"
        Case Else: QREclName = "?"
    End Select
End Function
