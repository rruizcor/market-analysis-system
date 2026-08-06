Attribute VB_Name = "modQREncode"
'==============================================================
' modQREncode
'
' Offline QR Code encoder (ISO/IEC 18004), versions 1-10.
'
' This module is a direct port of tools/qr_reference.py, which is validated
' against ISO/IEC 18004 worked examples, an independently written encoder and a
' decode round-trip. The port is verified inside Excel by modSelfTest against
' the frozen vectors in modQRVectors. Run modSelfTest.RunAllSelfTests after any
' change here, and before first production use on a new machine.
'
' HIPAA note: everything in this module is pure computation on in-memory values.
' It makes no network calls, writes no files, and has no external dependencies,
' so encoding a specimen identifier never discloses it outside this process.
' Do not replace this module with a web QR service -- see docs/HIPAA-COMPLIANCE.md
' section "Why the encoder is local".
'
' Depends on: modQRTables (generated)
'==============================================================
Option Explicit

' Encoding modes. Values are the ISO mode indicators' logical ids, matching the
' reference encoder; the 4-bit indicators written into the stream are separate.
Public Const QR_MODE_NUMERIC As Long = 1
Public Const QR_MODE_ALNUM As Long = 2
Public Const QR_MODE_BYTE As Long = 4

' Sentinel for a module that has not been written yet. Byte cannot hold -1, so
' an out-of-range value stands in for the reference implementation's _UNSET.
Private Const MODULE_UNSET As Byte = 255

Private Const ALNUM_CHARSET As String = _
    "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ $%*+-./:"

Private mGfExp(0 To 511) As Long
Private mGfLog(0 To 255) As Long
Private mGfReady As Boolean

Private Type TBitBuffer
    bits() As Byte
    count As Long
End Type

'--------------------------------------------------------------
' Public API
'--------------------------------------------------------------

' Encodes text as a QR symbol and returns the module matrix.
'
' Returns a 2D Byte array indexed (row, col), 0-based, where 1 is a dark module
' and 0 is light. The quiet zone is NOT included; renderers must add four
' modules of light margin on every side or scanners will struggle.
'
'   ecl       - ECL_L, ECL_M, ECL_Q or ECL_H
'   outVersion, outMask - receive the version and mask pattern actually used
'   forceMask - -1 (default) selects the lowest-penalty mask; 0-7 forces one.
'               Forcing a mask is for self-tests only; production callers should
'               leave it at -1.
Public Function QREncode(ByVal text As String, ByVal ecl As Long, _
                         ByRef outVersion As Long, ByRef outMask As Long, _
                         Optional ByVal forceMask As Long = -1) As Byte()
    Dim mode As Long, version As Long
    Dim dataCodewords() As Long, finalCodewords() As Long
    Dim n As Long, m As Long
    Dim reserved() As Boolean
    Dim candidate() As Byte, best() As Byte
    Dim bestScore As Long, bestMask As Long, score As Long
    Dim maskFrom As Long, maskTo As Long
    Dim r As Long, c As Long

    If Len(text) = 0 Then
        Err.Raise vbObjectError + 1001, "QREncode", _
            "Cannot encode an empty payload."
    End If
    If ecl < ECL_L Or ecl > ECL_H Then
        Err.Raise vbObjectError + 1002, "QREncode", _
            "Invalid error-correction level: " & ecl
    End If

    mode = ChooseMode(text)
    version = ChooseVersion(text, ecl, mode)
    dataCodewords = EncodeDataCodewords(text, version, ecl, mode)
    finalCodewords = InterleaveWithEcc(dataCodewords, version, ecl)

    n = QRModuleCount(version)
    reserved = FunctionPatternMask(version)

    If forceMask < 0 Then
        maskFrom = 0
        maskTo = 7
    Else
        If forceMask > 7 Then
            Err.Raise vbObjectError + 1003, "QREncode", _
                "Invalid mask pattern: " & forceMask
        End If
        maskFrom = forceMask
        maskTo = forceMask
    End If

    bestScore = -1
    bestMask = maskFrom

    For m = maskFrom To maskTo
        candidate = BuildBaseMatrix(version)
        PlaceData candidate, version, finalCodewords, reserved
        For r = 0 To n - 1
            For c = 0 To n - 1
                If Not reserved(r, c) Then
                    If MaskCondition(m, r, c) Then
                        candidate(r, c) = 1 - candidate(r, c)
                    End If
                End If
            Next c
        Next r
        ApplyFormatInfo candidate, version, ecl, m

        If maskFrom = maskTo Then
            best = candidate
            bestMask = m
            Exit For
        End If

        score = PenaltyScore(candidate)
        If bestScore < 0 Or score < bestScore Then
            bestScore = score
            bestMask = m
            best = candidate
        End If
    Next m

    outVersion = version
    outMask = bestMask
    QREncode = best
End Function

' Module count (width and height) of a version's symbol, excluding quiet zone.
Public Function QRModuleCount(ByVal version As Long) As Long
    QRModuleCount = version * 4 + 17
End Function

' Smallest version that fits text at the given error-correction level, or an
' error if the payload is too long for QR_MAX_VERSION. Callers that want to
' report capacity to the user can call this directly.
Public Function QRRequiredVersion(ByVal text As String, ByVal ecl As Long) As Long
    QRRequiredVersion = ChooseVersion(text, ecl, ChooseMode(text))
End Function

'--------------------------------------------------------------
' Bit helpers. VBA has no shift operators, so these stand in. All values handled
' here are well under 2^20, so Long arithmetic cannot overflow.
'--------------------------------------------------------------

Private Function ShiftLeft(ByVal value As Long, ByVal places As Long) As Long
    ShiftLeft = value * (2 ^ places)
End Function

Private Function ShiftRight(ByVal value As Long, ByVal places As Long) As Long
    ShiftRight = value \ (2 ^ places)
End Function

Private Function BitLength(ByVal value As Long) As Long
    Dim n As Long
    Do While value > 0
        n = n + 1
        value = value \ 2
    Loop
    BitLength = n
End Function

'--------------------------------------------------------------
' GF(256) arithmetic and Reed-Solomon, primitive polynomial 0x11D
'--------------------------------------------------------------

Private Sub InitGf()
    Dim i As Long, x As Long
    If mGfReady Then Exit Sub
    x = 1
    For i = 0 To 254
        mGfExp(i) = x
        mGfLog(x) = i
        x = x * 2
        If x >= 256 Then x = x Xor &H11D
    Next i
    For i = 255 To 511
        mGfExp(i) = mGfExp(i - 255)
    Next i
    mGfReady = True
End Sub

Private Function GfMul(ByVal a As Long, ByVal b As Long) As Long
    If a = 0 Or b = 0 Then
        GfMul = 0
    Else
        InitGf
        GfMul = mGfExp(mGfLog(a) + mGfLog(b))
    End If
End Function

' Generator polynomial coefficients for the given degree, highest power first.
Private Function RsGeneratorPoly(ByVal degree As Long) As Long()
    Dim poly() As Long, nxt() As Long
    Dim i As Long, j As Long

    InitGf
    ReDim poly(0 To 0)
    poly(0) = 1

    For i = 0 To degree - 1
        ReDim nxt(0 To UBound(poly) + 1)
        For j = 0 To UBound(poly)
            nxt(j) = nxt(j) Xor poly(j)
            nxt(j + 1) = nxt(j + 1) Xor GfMul(poly(j), mGfExp(i))
        Next j
        poly = nxt
    Next i

    RsGeneratorPoly = poly
End Function

' Error-correction codewords for one block of data codewords.
Private Function RsEncode(ByRef data() As Long, ByVal ecCount As Long) As Long()
    Dim gen() As Long, remainder() As Long
    Dim i As Long, k As Long, factor As Long

    gen = RsGeneratorPoly(ecCount)
    ReDim remainder(0 To ecCount - 1)

    For k = LBound(data) To UBound(data)
        factor = data(k) Xor remainder(0)
        ' Shift the remainder left one codeword.
        For i = 0 To ecCount - 2
            remainder(i) = remainder(i + 1)
        Next i
        remainder(ecCount - 1) = 0
        If factor <> 0 Then
            For i = 0 To ecCount - 1
                remainder(i) = remainder(i) Xor GfMul(gen(i + 1), factor)
            Next i
        End If
    Next k

    RsEncode = remainder
End Function

'--------------------------------------------------------------
' Bit buffer
'--------------------------------------------------------------

Private Sub BitBufInit(ByRef buf As TBitBuffer)
    ReDim buf.bits(0 To 255)
    buf.count = 0
End Sub

Private Sub BitBufAppend(ByRef buf As TBitBuffer, ByVal value As Long, _
                         ByVal length As Long)
    Dim i As Long
    If length <= 0 Then Exit Sub
    If buf.count + length > UBound(buf.bits) + 1 Then
        ReDim Preserve buf.bits(0 To (buf.count + length) * 2)
    End If
    For i = length - 1 To 0 Step -1
        buf.bits(buf.count) = CByte(ShiftRight(value, i) And 1)
        buf.count = buf.count + 1
    Next i
End Sub

'--------------------------------------------------------------
' Mode, version and data encoding
'--------------------------------------------------------------

Private Function ChooseMode(ByVal text As String) As Long
    Dim i As Long, ch As String, allDigits As Boolean, allAlnum As Boolean

    allDigits = True
    allAlnum = True
    For i = 1 To Len(text)
        ch = Mid$(text, i, 1)
        If ch < "0" Or ch > "9" Then allDigits = False
        If InStr(1, ALNUM_CHARSET, ch, vbBinaryCompare) = 0 Then allAlnum = False
    Next i

    If allDigits Then
        ChooseMode = QR_MODE_NUMERIC
    ElseIf allAlnum Then
        ChooseMode = QR_MODE_ALNUM
    Else
        ChooseMode = QR_MODE_BYTE
    End If
End Function

' Encodes text to bytes: ISO-8859-1 when every code point fits in one byte,
' otherwise UTF-8. This mirrors the reference encoder's fallback order so both
' produce identical symbols for the same input.
Private Function TextToBytes(ByVal text As String) As Byte()
    Dim i As Long, cp As Long, n As Long, low As Long
    Dim needsUtf8 As Boolean
    Dim out() As Byte

    ' AscW returns a signed Integer, so mask to get the unsigned code unit.
    For i = 1 To Len(text)
        cp = AscW(Mid$(text, i, 1)) And &HFFFF&
        If cp > 255 Then needsUtf8 = True
    Next i

    If Not needsUtf8 Then
        ReDim out(0 To Len(text) - 1)
        For i = 1 To Len(text)
            out(i - 1) = CByte(AscW(Mid$(text, i, 1)) And &HFF&)
        Next i
        TextToBytes = out
        Exit Function
    End If

    ' UTF-8. Worst case is four bytes per code unit.
    ReDim out(0 To Len(text) * 4 - 1)
    n = 0
    i = 1
    Do While i <= Len(text)
        cp = AscW(Mid$(text, i, 1)) And &HFFFF&
        If cp >= &HD800& And cp <= &HDBFF& And i < Len(text) Then
            ' High surrogate followed by a low surrogate: combine to one code point.
            low = AscW(Mid$(text, i + 1, 1)) And &HFFFF&
            If low >= &HDC00& And low <= &HDFFF& Then
                cp = &H10000& + (cp - &HD800&) * &H400& + (low - &HDC00&)
                i = i + 1
            End If
        End If

        If cp < &H80& Then
            out(n) = CByte(cp): n = n + 1
        ElseIf cp < &H800& Then
            out(n) = CByte(&HC0& Or ShiftRight(cp, 6)): n = n + 1
            out(n) = CByte(&H80& Or (cp And &H3F&)): n = n + 1
        ElseIf cp < &H10000& Then
            out(n) = CByte(&HE0& Or ShiftRight(cp, 12)): n = n + 1
            out(n) = CByte(&H80& Or (ShiftRight(cp, 6) And &H3F&)): n = n + 1
            out(n) = CByte(&H80& Or (cp And &H3F&)): n = n + 1
        Else
            out(n) = CByte(&HF0& Or ShiftRight(cp, 18)): n = n + 1
            out(n) = CByte(&H80& Or (ShiftRight(cp, 12) And &H3F&)): n = n + 1
            out(n) = CByte(&H80& Or (ShiftRight(cp, 6) And &H3F&)): n = n + 1
            out(n) = CByte(&H80& Or (cp And &H3F&)): n = n + 1
        End If
        i = i + 1
    Loop

    ReDim Preserve out(0 To n - 1)
    TextToBytes = out
End Function

' Character count written into the count indicator: byte mode counts bytes,
' the other modes count characters.
Private Function CharCountForMode(ByVal text As String, ByVal mode As Long) As Long
    Dim b() As Byte
    If mode = QR_MODE_BYTE Then
        b = TextToBytes(text)
        CharCountForMode = UBound(b) - LBound(b) + 1
    Else
        CharCountForMode = Len(text)
    End If
End Function

Private Function PayloadBitLength(ByVal text As String, ByVal mode As Long) As Long
    Dim groups As Long, rem_ As Long, bits As Long

    Select Case mode
        Case QR_MODE_NUMERIC
            groups = Len(text) \ 3
            rem_ = Len(text) Mod 3
            bits = groups * 10
            If rem_ = 1 Then
                bits = bits + 4
            ElseIf rem_ = 2 Then
                bits = bits + 7
            End If
            PayloadBitLength = bits
        Case QR_MODE_ALNUM
            PayloadBitLength = (Len(text) \ 2) * 11 + (Len(text) Mod 2) * 6
        Case Else
            PayloadBitLength = CharCountForMode(text, QR_MODE_BYTE) * 8
    End Select
End Function

Private Function ChooseVersion(ByVal text As String, ByVal ecl As Long, _
                               ByVal mode As Long) As Long
    Dim version As Long, needed As Long, capacityBits As Long

    For version = 1 To QR_MAX_VERSION
        capacityBits = QRDataCodewords(version, ecl) * 8
        needed = 4 + QRCharCountBits(version, mode) + PayloadBitLength(text, mode)
        If needed <= capacityBits Then
            ChooseVersion = version
            Exit Function
        End If
    Next version

    Err.Raise vbObjectError + 1004, "QREncode", _
        Len(text) & " characters do not fit in QR version " & QR_MAX_VERSION & _
        " at ECC level " & QREclName(ecl) & ". Shorten the payload -- a label " & _
        "symbol must stay small enough to scan at cryo-label module sizes."
End Function

Private Function ModeIndicator(ByVal mode As Long) As Long
    Select Case mode
        Case QR_MODE_NUMERIC: ModeIndicator = 1
        Case QR_MODE_ALNUM: ModeIndicator = 2
        Case QR_MODE_BYTE: ModeIndicator = 4
        Case Else: Err.Raise 5, "ModeIndicator", "bad mode"
    End Select
End Function

Private Function EncodeDataCodewords(ByVal text As String, ByVal version As Long, _
                                     ByVal ecl As Long, ByVal mode As Long) As Long()
    Dim buf As TBitBuffer
    Dim i As Long, rem_ As Long, hi As Long, lo As Long
    Dim capacityBits As Long, padIndex As Long
    Dim b() As Byte
    Dim out() As Long, byteVal As Long, j As Long

    BitBufInit buf
    BitBufAppend buf, ModeIndicator(mode), 4
    BitBufAppend buf, CharCountForMode(text, mode), QRCharCountBits(version, mode)

    Select Case mode
        Case QR_MODE_NUMERIC
            For i = 1 To Len(text) - (Len(text) Mod 3) Step 3
                BitBufAppend buf, CLng(Mid$(text, i, 3)), 10
            Next i
            rem_ = Len(text) Mod 3
            If rem_ = 1 Then
                BitBufAppend buf, CLng(Right$(text, 1)), 4
            ElseIf rem_ = 2 Then
                BitBufAppend buf, CLng(Right$(text, 2)), 7
            End If

        Case QR_MODE_ALNUM
            For i = 1 To Len(text) - (Len(text) Mod 2) Step 2
                hi = InStr(1, ALNUM_CHARSET, Mid$(text, i, 1), vbBinaryCompare) - 1
                lo = InStr(1, ALNUM_CHARSET, Mid$(text, i + 1, 1), vbBinaryCompare) - 1
                BitBufAppend buf, hi * 45 + lo, 11
            Next i
            If Len(text) Mod 2 = 1 Then
                hi = InStr(1, ALNUM_CHARSET, Right$(text, 1), vbBinaryCompare) - 1
                BitBufAppend buf, hi, 6
            End If

        Case Else
            b = TextToBytes(text)
            For i = LBound(b) To UBound(b)
                BitBufAppend buf, b(i), 8
            Next i
    End Select

    capacityBits = QRDataCodewords(version, ecl) * 8

    ' Terminator: up to four zero bits, truncated at capacity.
    BitBufAppend buf, 0, IIf(capacityBits - buf.count < 4, _
                             capacityBits - buf.count, 4)
    ' Pad to a byte boundary.
    If buf.count Mod 8 <> 0 Then
        BitBufAppend buf, 0, 8 - (buf.count Mod 8)
    End If
    ' Pad codewords alternate 0xEC / 0x11.
    padIndex = 0
    Do While buf.count < capacityBits
        If padIndex Mod 2 = 0 Then
            BitBufAppend buf, &HEC&, 8
        Else
            BitBufAppend buf, &H11&, 8
        End If
        padIndex = padIndex + 1
    Loop

    ReDim out(0 To buf.count \ 8 - 1)
    For i = 0 To buf.count \ 8 - 1
        byteVal = 0
        For j = 0 To 7
            byteVal = byteVal * 2 + buf.bits(i * 8 + j)
        Next j
        out(i) = byteVal
    Next i

    EncodeDataCodewords = out
End Function

' Splits data into Reed-Solomon blocks, computes each block's error correction,
' then interleaves data and error-correction codewords as the standard requires.
Private Function InterleaveWithEcc(ByRef dataCodewords() As Long, _
                                   ByVal version As Long, _
                                   ByVal ecl As Long) As Long()
    Dim ecPerBlock As Long, g1Blocks As Long, g1Data As Long
    Dim g2Blocks As Long, g2Data As Long
    Dim totalBlocks As Long, maxData As Long
    Dim blockLen() As Long
    Dim blockStart() As Long
    Dim ecBlocks() As Long          ' flattened: block * ecPerBlock + index
    Dim block() As Long
    Dim ec() As Long
    Dim out() As Long
    Dim b As Long, i As Long, pos As Long, outIndex As Long

    QRGetEccSpec version, ecl, ecPerBlock, g1Blocks, g1Data, g2Blocks, g2Data
    totalBlocks = g1Blocks + g2Blocks

    ReDim blockLen(0 To totalBlocks - 1)
    ReDim blockStart(0 To totalBlocks - 1)
    pos = LBound(dataCodewords)
    For b = 0 To totalBlocks - 1
        If b < g1Blocks Then
            blockLen(b) = g1Data
        Else
            blockLen(b) = g2Data
        End If
        blockStart(b) = pos
        pos = pos + blockLen(b)
    Next b

    ReDim ecBlocks(0 To totalBlocks * ecPerBlock - 1)
    For b = 0 To totalBlocks - 1
        ReDim block(0 To blockLen(b) - 1)
        For i = 0 To blockLen(b) - 1
            block(i) = dataCodewords(blockStart(b) + i)
        Next i
        ec = RsEncode(block, ecPerBlock)
        For i = 0 To ecPerBlock - 1
            ecBlocks(b * ecPerBlock + i) = ec(i)
        Next i
    Next b

    maxData = g1Data
    If g2Blocks > 0 And g2Data > maxData Then maxData = g2Data

    ReDim out(0 To QRTotalCodewords(version) - 1)
    outIndex = 0

    ' Data codewords, taken one position at a time across every block.
    For i = 0 To maxData - 1
        For b = 0 To totalBlocks - 1
            If i < blockLen(b) Then
                out(outIndex) = dataCodewords(blockStart(b) + i)
                outIndex = outIndex + 1
            End If
        Next b
    Next i

    ' Then error-correction codewords, likewise interleaved.
    For i = 0 To ecPerBlock - 1
        For b = 0 To totalBlocks - 1
            out(outIndex) = ecBlocks(b * ecPerBlock + i)
            outIndex = outIndex + 1
        Next b
    Next i

    InterleaveWithEcc = out
End Function

'--------------------------------------------------------------
' Matrix construction
'--------------------------------------------------------------

Private Function NewMatrix(ByVal version As Long) As Byte()
    Dim m() As Byte, n As Long, r As Long, c As Long
    n = QRModuleCount(version)
    ReDim m(0 To n - 1, 0 To n - 1)
    For r = 0 To n - 1
        For c = 0 To n - 1
            m(r, c) = MODULE_UNSET
        Next c
    Next r
    NewMatrix = m
End Function

' A matrix with every function pattern in place and format areas reserved, but
' no data written yet.
Private Function BuildBaseMatrix(ByVal version As Long) As Byte()
    Dim m() As Byte, n As Long
    n = QRModuleCount(version)
    m = NewMatrix(version)
    PlaceFinder m, 0, 0
    PlaceFinder m, 0, n - 7
    PlaceFinder m, n - 7, 0
    PlaceAlignment m, version
    PlaceTiming m, version
    ReserveFormatAreas m, version
    BuildBaseMatrix = m
End Function

' Draws a 7x7 finder pattern plus its light separator ring.
Private Sub PlaceFinder(ByRef m() As Byte, ByVal row As Long, ByVal col As Long)
    Dim dr As Long, dc As Long, r As Long, c As Long, n As Long, inner As Long
    n = UBound(m, 1) + 1
    For dr = -1 To 7
        For dc = -1 To 7
            r = row + dr
            c = col + dc
            If r >= 0 And r < n And c >= 0 And c < n Then
                If dr = -1 Or dc = -1 Or dr = 7 Or dc = 7 Then
                    m(r, c) = 0                     ' separator
                Else
                    inner = Abs(dr - 3)
                    If Abs(dc - 3) > inner Then inner = Abs(dc - 3)
                    If inner = 2 Then
                        m(r, c) = 0                 ' light ring
                    Else
                        m(r, c) = 1
                    End If
                End If
            End If
        Next dc
    Next dr
End Sub

Private Sub PlaceAlignment(ByRef m() As Byte, ByVal version As Long)
    Dim centres() As Long, count As Long
    Dim i As Long, j As Long, r As Long, c As Long
    Dim dr As Long, dc As Long, ring As Long, n As Long

    QRAlignmentCentres version, centres, count
    If count = 0 Then Exit Sub
    n = QRModuleCount(version)

    For i = 0 To count - 1
        For j = 0 To count - 1
            r = centres(i)
            c = centres(j)
            ' Skip the three centres that collide with finder patterns.
            If Not ((r = 6 And c = 6) Or (r = 6 And c = n - 7) _
                    Or (r = n - 7 And c = 6)) Then
                For dr = -2 To 2
                    For dc = -2 To 2
                        ring = Abs(dr)
                        If Abs(dc) > ring Then ring = Abs(dc)
                        If ring = 1 Then
                            m(r + dr, c + dc) = 0
                        Else
                            m(r + dr, c + dc) = 1
                        End If
                    Next dc
                Next dr
            End If
        Next j
    Next i
End Sub

Private Sub PlaceTiming(ByRef m() As Byte, ByVal version As Long)
    Dim i As Long, n As Long, bit As Byte
    n = QRModuleCount(version)
    For i = 8 To n - 9
        If i Mod 2 = 0 Then bit = 1 Else bit = 0
        If m(6, i) = MODULE_UNSET Then m(6, i) = bit
        If m(i, 6) = MODULE_UNSET Then m(i, 6) = bit
    Next i
End Sub

' Marks the format-information, dark-module and version-information positions as
' occupied so data placement skips them. Their real values are written later by
' ApplyFormatInfo, once the mask is known.
Private Sub ReserveFormatAreas(ByRef m() As Byte, ByVal version As Long)
    Dim i As Long, j As Long, n As Long
    n = QRModuleCount(version)

    m(n - 8, 8) = 1                                 ' dark module

    For i = 0 To 8
        If m(8, i) = MODULE_UNSET Then m(8, i) = 0
        If m(i, 8) = MODULE_UNSET Then m(i, 8) = 0
    Next i
    For i = 0 To 7
        If m(8, n - 1 - i) = MODULE_UNSET Then m(8, n - 1 - i) = 0
        If m(n - 1 - i, 8) = MODULE_UNSET Then m(n - 1 - i, 8) = 0
    Next i

    If version >= 7 Then
        For i = 0 To 5
            For j = 0 To 2
                m(n - 11 + j, i) = 0
                m(i, n - 11 + j) = 0
            Next j
        Next i
    End If
End Sub

' True where a module belongs to a function pattern and must not carry data.
Private Function FunctionPatternMask(ByVal version As Long) As Boolean()
    Dim probe() As Byte, res() As Boolean
    Dim n As Long, r As Long, c As Long

    n = QRModuleCount(version)
    probe = BuildBaseMatrix(version)
    ReDim res(0 To n - 1, 0 To n - 1)
    For r = 0 To n - 1
        For c = 0 To n - 1
            res(r, c) = (probe(r, c) <> MODULE_UNSET)
        Next c
    Next r
    FunctionPatternMask = res
End Function

' Writes the codeword bit stream into the data region: upward and downward in
' two-module-wide columns from the bottom right, skipping the timing column.
Private Sub PlaceData(ByRef m() As Byte, ByVal version As Long, _
                      ByRef codewords() As Long, ByRef reserved() As Boolean)
    Dim n As Long, totalBits As Long
    Dim bits() As Byte
    Dim i As Long, j As Long, idx As Long
    Dim col As Long, row As Long, upward As Boolean
    Dim step_ As Long, rowFrom As Long, rowTo As Long
    Dim c As Long, which As Long

    n = QRModuleCount(version)
    totalBits = (UBound(codewords) - LBound(codewords) + 1) * 8 _
                + QRRemainderBits(version)
    ReDim bits(0 To totalBits - 1)

    idx = 0
    For i = LBound(codewords) To UBound(codewords)
        For j = 7 To 0 Step -1
            bits(idx) = CByte(ShiftRight(codewords(i), j) And 1)
            idx = idx + 1
        Next j
    Next i
    ' Remainder bits are already zero from the ReDim.

    idx = 0
    col = n - 1
    upward = True
    Do While col > 0
        If col = 6 Then col = col - 1        ' skip the vertical timing column

        If upward Then
            rowFrom = n - 1: rowTo = 0: step_ = -1
        Else
            rowFrom = 0: rowTo = n - 1: step_ = 1
        End If

        For row = rowFrom To rowTo Step step_
            For which = 0 To 1
                c = col - which
                If Not reserved(row, c) Then
                    If idx < totalBits Then
                        m(row, c) = bits(idx)
                    Else
                        m(row, c) = 0
                    End If
                    idx = idx + 1
                End If
            Next which
        Next row

        col = col - 2
        upward = Not upward
    Loop
End Sub

Private Function MaskCondition(ByVal mask As Long, ByVal row As Long, _
                               ByVal col As Long) As Boolean
    Select Case mask
        Case 0: MaskCondition = ((row + col) Mod 2 = 0)
        Case 1: MaskCondition = (row Mod 2 = 0)
        Case 2: MaskCondition = (col Mod 3 = 0)
        Case 3: MaskCondition = ((row + col) Mod 3 = 0)
        Case 4: MaskCondition = (((row \ 2) + (col \ 3)) Mod 2 = 0)
        Case 5: MaskCondition = (((row * col) Mod 2) + ((row * col) Mod 3) = 0)
        Case 6: MaskCondition = ((((row * col) Mod 2) + _
                                  ((row * col) Mod 3)) Mod 2 = 0)
        Case 7: MaskCondition = ((((row + col) Mod 2) + _
                                  ((row * col) Mod 3)) Mod 2 = 0)
        Case Else: Err.Raise 5, "MaskCondition", "invalid mask " & mask
    End Select
End Function

' 15-bit BCH format information for a 5-bit value (2 bits ECC level, 3 bits mask).
Private Function BchFormat(ByVal value As Long) As Long
    Dim d As Long
    d = ShiftLeft(value, 10)
    Do While BitLength(d) - 1 >= 10
        d = d Xor ShiftLeft(&H537&, BitLength(d) - 1 - 10)
    Loop
    BchFormat = (ShiftLeft(value, 10) Or d) Xor &H5412&
End Function

' 18-bit BCH version information, used by versions 7 and above.
Private Function BchVersion(ByVal version As Long) As Long
    Dim d As Long
    d = ShiftLeft(version, 12)
    Do While BitLength(d) - 1 >= 12
        d = d Xor ShiftLeft(&H1F25&, BitLength(d) - 1 - 12)
    Loop
    BchVersion = ShiftLeft(version, 12) Or d
End Function

' Writes both copies of the format information, the dark module, and (for
' versions 7 and up) both copies of the version information.
'
' The two vertical strips run in opposite directions to their horizontal
' counterparts. Reversing either one still yields a symbol that looks correct
' but advertises the wrong mask, so scanners misread it -- modSelfTest pins this.
Private Sub ApplyFormatInfo(ByRef m() As Byte, ByVal version As Long, _
                            ByVal ecl As Long, ByVal mask As Long)
    Dim n As Long, fmt As Long, ver As Long, i As Long, bit As Byte

    n = QRModuleCount(version)
    fmt = BchFormat(ShiftLeft(QREclFormatBits(ecl), 3) Or mask)

    ' Copy 1, around the top-left finder: bits 14..9 across row 8.
    For i = 0 To 5
        m(8, i) = CByte(ShiftRight(fmt, 14 - i) And 1)
    Next i
    m(8, 7) = CByte(ShiftRight(fmt, 8) And 1)
    m(8, 8) = CByte(ShiftRight(fmt, 7) And 1)
    m(7, 8) = CByte(ShiftRight(fmt, 6) And 1)
    ' Bits 5..0 upward in column 8, rows 5..0. Row 6 is the timing pattern.
    For i = 0 To 5
        m(i, 8) = CByte(ShiftRight(fmt, i) And 1)
    Next i

    ' Copy 2: bits 0..7 along row 8 from the right edge inward.
    For i = 0 To 7
        m(8, n - 1 - i) = CByte(ShiftRight(fmt, i) And 1)
    Next i
    ' Bits 14..8 upward in column 8 from the bottom edge.
    For i = 0 To 6
        m(n - 1 - i, 8) = CByte(ShiftRight(fmt, 14 - i) And 1)
    Next i
    m(n - 8, 8) = 1                                 ' dark module

    If version >= 7 Then
        ver = BchVersion(version)
        For i = 0 To 17
            bit = CByte(ShiftRight(ver, i) And 1)
            m(n - 11 + (i Mod 3), i \ 3) = bit
            m(i \ 3, n - 11 + (i Mod 3)) = bit
        Next i
    End If
End Sub

'--------------------------------------------------------------
' Mask penalty scoring (ISO/IEC 18004 section 8.8.2)
'--------------------------------------------------------------

Private Function PenaltyScore(ByRef m() As Byte) As Long
    Dim n As Long, score As Long
    Dim r As Long, c As Long, i As Long
    Dim runColour As Long, runLen As Long, cell As Long
    Dim dark As Long, deviation As Long
    Dim matched As Boolean, k As Long

    n = UBound(m, 1) + 1

    ' Rule 1: runs of five or more same-coloured modules in a row or column.
    For r = 0 To n - 1
        runColour = m(r, 0): runLen = 1
        For c = 1 To n - 1
            cell = m(r, c)
            If cell = runColour Then
                runLen = runLen + 1
            Else
                If runLen >= 5 Then score = score + 3 + (runLen - 5)
                runColour = cell: runLen = 1
            End If
        Next c
        If runLen >= 5 Then score = score + 3 + (runLen - 5)
    Next r
    For c = 0 To n - 1
        runColour = m(0, c): runLen = 1
        For r = 1 To n - 1
            cell = m(r, c)
            If cell = runColour Then
                runLen = runLen + 1
            Else
                If runLen >= 5 Then score = score + 3 + (runLen - 5)
                runColour = cell: runLen = 1
            End If
        Next r
        If runLen >= 5 Then score = score + 3 + (runLen - 5)
    Next c

    ' Rule 2: every 2x2 block of one colour.
    For r = 0 To n - 2
        For c = 0 To n - 2
            If m(r, c) = m(r, c + 1) And m(r, c) = m(r + 1, c) _
               And m(r, c) = m(r + 1, c + 1) Then
                score = score + 3
            End If
        Next c
    Next r

    ' Rule 3: finder-like 1:1:3:1:1 patterns with a four-module light margin.
    For r = 0 To n - 1
        For c = 0 To n - 11
            If MatchesFinderLike(m, r, c, True) Then score = score + 40
        Next c
    Next r
    For c = 0 To n - 1
        For r = 0 To n - 11
            If MatchesFinderLike(m, r, c, False) Then score = score + 40
        Next r
    Next c

    ' Rule 4: deviation of the dark-module ratio from 50%, in 5% steps.
    ' Computed on the unrounded ratio: flooring the percentage first shifts the
    ' step boundary for ratios below 50% and can change the selected mask.
    dark = 0
    For r = 0 To n - 1
        For c = 0 To n - 1
            dark = dark + m(r, c)
        Next c
    Next r
    deviation = Abs(dark * 200 - 100 * n * n)
    score = score + 10 * (deviation \ (10 * n * n))

    PenaltyScore = score
End Function

' Tests the 11-module window starting at (row, col) against the two finder-like
' patterns 10111010000 and 00001011101, horizontally or vertically.
Private Function MatchesFinderLike(ByRef m() As Byte, ByVal row As Long, _
                                   ByVal col As Long, _
                                   ByVal horizontal As Boolean) As Boolean
    Const P1 As String = "10111010000"
    Const P2 As String = "00001011101"
    Dim window As String, i As Long

    window = Space$(11)
    For i = 0 To 10
        If horizontal Then
            Mid$(window, i + 1, 1) = CStr(m(row, col + i))
        Else
            Mid$(window, i + 1, 1) = CStr(m(row + i, col))
        End If
    Next i

    MatchesFinderLike = (window = P1) Or (window = P2)
End Function
