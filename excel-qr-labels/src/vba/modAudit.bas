Attribute VB_Name = "modAudit"
'==============================================================
' modAudit
'
' Append-only local audit log, implementing the HIPAA Security Rule's audit
' controls standard (45 CFR 164.312(b)): "implement hardware, software, and/or
' procedural mechanisms that record and examine activity in information systems
' containing or using electronic protected health information."
'
' WHAT IS LOGGED
'   Who (operating-system account, plus Excel's display name so a mismatch
'   between them is visible), when, what action, which accession identifiers,
'   how many labels, on which machine, and whether the encoder self-test had
'   passed. That is the minimum needed to answer "who printed a label for this
'   specimen, and when" -- which is the question an audit or an incident
'   actually asks.
'
' WHAT IS NOT LOGGED
'   No patient name, date of birth or medical record number. The log records
'   internal accession identifiers only, matching what goes on the label. The
'   log is still sensitive: an accession identifier is PHI once it can be linked
'   back to a person, so the log directory needs the same access controls as the
'   specimen workbook.
'
' INTEGRITY -- READ THIS BEFORE RELYING ON THE HASH CHAIN
'   Each line carries a CRC32 over its own content chained with the previous
'   line's value, so deleting or editing a line in the middle breaks the chain
'   and is detectable. This is TAMPER-EVIDENT, NOT TAMPER-PROOF: CRC32 is not a
'   cryptographic hash, and anyone who can write the file can recompute the
'   whole chain. It defends against casual editing and accidental truncation,
'   nothing more. Real integrity protection is filesystem permissions that allow
'   append but not rewrite, plus shipping the log to a write-once store or SIEM.
'   Do not represent this chain as a cryptographic seal in a risk analysis.
'
' Depends on: modConfig
'==============================================================
Option Explicit

Private Const LOG_FILE_PREFIX As String = "qr-label-audit-"
Private Const LOG_SCHEMA_VERSION As String = "1"

' Field separator. Tab is used because it cannot appear in an accession
' identifier (modPayload's allow-list excludes it), so no field can be forged by
' embedding a separator.
Private Const FS As String = vbTab

Private mLastCrc As Long
Private mLastCrcLoaded As Boolean
Private mCrcTable(0 To 255) As Long
Private mCrcTableReady As Boolean

'--------------------------------------------------------------
' Public logging API
'--------------------------------------------------------------

' Records one auditable event.
'
'   action      - short verb, e.g. "PRINT_SHEET", "PREVIEW", "SELFTEST_PASS"
'   payloads    - identifiers involved. Pass the payloads actually encoded.
'   labelCount  - number of labels produced
'   detail      - free text; must not contain PHI
'
' Returns True when the entry was written. A False return means the event was
' NOT recorded, which callers must treat as a failure of the run: an unlogged
' print is an unauditable print. LogEvent never raises, so a locked log file
' cannot leave the caller in an unknown state.
Public Function LogEvent(ByVal action As String, _
                         ByVal payloads As String, _
                         ByVal labelCount As Long, _
                         Optional ByVal detail As String = "") As Boolean
    Dim line As String, path As String
    Dim crc As Long
    Dim fileNum As Integer

    On Error GoTo Failed

    path = CurrentLogPath()
    If Len(path) = 0 Then Exit Function

    EnsureChainLoaded path

    line = LOG_SCHEMA_VERSION & FS & _
           IsoTimestamp() & FS & _
           Sanitise(OperatorId()) & FS & _
           Sanitise(OperatorDisplayName()) & FS & _
           Sanitise(MachineName()) & FS & _
           Sanitise(action) & FS & _
           CStr(labelCount) & FS & _
           Sanitise(payloads) & FS & _
           Sanitise(detail)

    crc = Crc32OfString(CStr(mLastCrc) & line)
    line = line & FS & Right$("00000000" & Hex$(crc), 8)

    fileNum = FreeFile
    Open path For Append As #fileNum
    Print #fileNum, line
    Close #fileNum

    mLastCrc = crc
    LogEvent = True
    Exit Function

Failed:
    ' Close the handle if the failure happened after Open.
    On Error Resume Next
    If fileNum <> 0 Then Close #fileNum
    On Error GoTo 0
    LogEvent = False
End Function

' Convenience wrapper for the common case of one specimen.
Public Function LogSingle(ByVal action As String, ByVal payload As String, _
                          Optional ByVal detail As String = "") As Boolean
    LogSingle = LogEvent(action, payload, 1, detail)
End Function

'--------------------------------------------------------------
' Log location
'--------------------------------------------------------------

' One file per month keeps individual files reviewable while avoiding the
' rotation logic a size-based scheme would need.
Public Function CurrentLogPath() As String
    Dim dir As String
    dir = ResolveLogDirectory()
    If Len(dir) = 0 Then Exit Function
    CurrentLogPath = dir & LOG_FILE_PREFIX & Format$(Now(), "yyyy-mm") & ".tsv"
End Function

Private Function ResolveLogDirectory() As String
    Dim dir As String

    dir = AuditLogDirectory()
    If Len(dir) = 0 Then
        On Error Resume Next
        dir = ThisWorkbook.path
        On Error GoTo 0
    End If
    If Len(dir) = 0 Then Exit Function

    If Right$(dir, 1) <> Application.PathSeparator Then
        dir = dir & Application.PathSeparator
    End If

    ' Confirm the directory exists; do not create it. A missing configured
    ' directory is a deployment error and should surface as a failed log write
    ' rather than be papered over by writing somewhere unexpected.
    If Len(Dir$(dir, vbDirectory)) = 0 Then Exit Function

    ResolveLogDirectory = dir
End Function

' True when the log can actually be appended to. Call this at start-up so a
' broken log path is reported before anyone tries to print.
Public Function AuditLogIsWritable() As Boolean
    AuditLogIsWritable = LogEvent("AUDIT_CHECK", "", 0, _
                                  "log writability probe")
End Function

'--------------------------------------------------------------
' Hash chain
'--------------------------------------------------------------

' Reads the last line's CRC so a new entry chains onto the existing file.
Private Sub EnsureChainLoaded(ByVal path As String)
    Dim fileNum As Integer
    Dim line As String, lastLine As String
    Dim parts() As String

    If mLastCrcLoaded Then Exit Sub
    mLastCrcLoaded = True
    mLastCrc = 0

    If Len(Dir$(path)) = 0 Then Exit Sub

    On Error GoTo Done
    fileNum = FreeFile
    Open path For Input As #fileNum
    Do While Not EOF(fileNum)
        Line Input #fileNum, line
        If Len(Trim$(line)) > 0 Then lastLine = line
    Loop
    Close #fileNum
    fileNum = 0

    If Len(lastLine) > 0 Then
        parts = Split(lastLine, FS)
        If UBound(parts) >= 0 Then
            mLastCrc = HexToLong(parts(UBound(parts)))
        End If
    End If
    Exit Sub

Done:
    On Error Resume Next
    If fileNum <> 0 Then Close #fileNum
    On Error GoTo 0
End Sub

' Recomputes the chain over a log file and reports the first line where it
' breaks. Returns 0 when the whole file verifies.
'
' This is the routine to run when reviewing a log, not a background check: it
' answers "has this file been edited since it was written", within the limits
' documented at the top of this module.
Public Function VerifyLogChain(ByVal path As String, _
                               ByRef outLineCount As Long) As Long
    Dim fileNum As Integer
    Dim line As String, body As String
    Dim parts() As String
    Dim prevCrc As Long, expected As Long, recorded As Long
    Dim lineNo As Long
    Dim sepPos As Long

    outLineCount = 0
    If Len(Dir$(path)) = 0 Then
        VerifyLogChain = -1
        Exit Function
    End If

    prevCrc = 0
    fileNum = FreeFile
    Open path For Input As #fileNum
    Do While Not EOF(fileNum)
        Line Input #fileNum, line
        If Len(Trim$(line)) > 0 Then
            lineNo = lineNo + 1
            sepPos = InStrRev(line, FS)
            If sepPos = 0 Then
                Close #fileNum
                outLineCount = lineNo
                VerifyLogChain = lineNo
                Exit Function
            End If
            body = Left$(line, sepPos - 1)
            recorded = HexToLong(Mid$(line, sepPos + 1))
            expected = Crc32OfString(CStr(prevCrc) & body)
            If expected <> recorded Then
                Close #fileNum
                outLineCount = lineNo
                VerifyLogChain = lineNo
                Exit Function
            End If
            prevCrc = recorded
        End If
    Loop
    Close #fileNum

    outLineCount = lineNo
    VerifyLogChain = 0
End Function

'--------------------------------------------------------------
' Helpers
'--------------------------------------------------------------

' ISO 8601 local time with the UTC offset, so entries from machines in different
' time zones -- or across a daylight-saving change -- remain comparable.
Private Function IsoTimestamp() As String
    IsoTimestamp = Format$(Now(), "yyyy-mm-dd") & "T" & _
                   Format$(Now(), "hh:nn:ss") & UtcOffsetString()
End Function

' Derives the UTC offset by comparing local time with UTC. Uses WMI where it is
' available and falls back to "Z"-less empty output rather than guessing wrong.
Private Function UtcOffsetString() As String
    Dim minutes As Long
    Dim sign As String

    minutes = UtcOffsetMinutes()
    If minutes = 32767 Then
        UtcOffsetString = ""            ' offset unknown; do not fabricate one
        Exit Function
    End If

    If minutes < 0 Then
        sign = "-"
        minutes = -minutes
    Else
        sign = "+"
    End If

    UtcOffsetString = sign & Format$(minutes \ 60, "00") & ":" & _
                      Format$(minutes Mod 60, "00")
End Function

' Returns the local UTC offset in minutes, or 32767 when it cannot be determined.
Private Function UtcOffsetMinutes() As Long
    Dim wmi As Object, items As Object, item As Object

    UtcOffsetMinutes = 32767
    On Error GoTo Unavailable
    Set wmi = GetObject("winmgmts:\\.\root\cimv2")
    Set items = wmi.ExecQuery("SELECT CurrentTimeZone FROM Win32_OperatingSystem")
    For Each item In items
        UtcOffsetMinutes = CLng(item.CurrentTimeZone)
        Exit Function
    Next item
    Exit Function

Unavailable:
    UtcOffsetMinutes = 32767
End Function

' Removes field separators and line breaks so a value cannot split or forge a
' record. Control characters become spaces rather than being dropped, so the
' length of a tampered value still looks wrong.
Private Function Sanitise(ByVal value As String) As String
    Dim s As String
    s = CStr(value)
    s = Replace(s, vbTab, " ")
    s = Replace(s, vbCr, " ")
    s = Replace(s, vbLf, " ")
    Sanitise = Trim$(s)
End Function

Private Function HexToLong(ByVal hexText As String) As Long
    Dim s As String
    s = Trim$(hexText)
    If Len(s) = 0 Then Exit Function
    On Error Resume Next
    HexToLong = CLng("&H" & s)
    On Error GoTo 0
End Function

'--------------------------------------------------------------
' CRC32
'--------------------------------------------------------------

Private Sub InitCrcTable()
    Dim i As Long, j As Long, crc As Long

    If mCrcTableReady Then Exit Sub

    For i = 0 To 255
        crc = i
        For j = 0 To 7
            If (crc And 1) <> 0 Then
                ' Shift right one bit, then XOR the reversed polynomial.
                crc = Rshift1(crc) Xor &HEDB88320
            Else
                crc = Rshift1(crc)
            End If
        Next j
        mCrcTable(i) = crc
    Next i

    mCrcTableReady = True
End Sub

' Logical right shift by one bit. VBA's \ operator is arithmetic on Longs, so a
' negative value (bit 31 set) would sign-extend and corrupt the CRC.
Private Function Rshift1(ByVal value As Long) As Long
    If value >= 0 Then
        Rshift1 = value \ 2
    Else
        ' Clear the sign bit, halve, then restore bit 30.
        Rshift1 = ((value And &H7FFFFFFF) \ 2) Or &H40000000
    End If
End Function

Private Function Crc32OfString(ByVal text As String) As Long
    Dim bytes() As Byte
    Dim i As Long, crc As Long, index As Long

    InitCrcTable

    ' Hash the UTF-8-independent byte view: VBA strings are UTF-16LE, and using
    ' the raw bytes keeps the value stable for the ASCII content we write.
    If Len(text) = 0 Then
        Crc32OfString = 0
        Exit Function
    End If

    bytes = StrConv(text, vbFromUnicode)

    crc = -1                                    ' 0xFFFFFFFF
    For i = LBound(bytes) To UBound(bytes)
        index = (crc Xor bytes(i)) And &HFF
        crc = Rshift8(crc) Xor mCrcTable(index)
    Next i

    Crc32OfString = crc Xor -1
End Function

' Logical right shift by eight bits, avoiding sign extension.
Private Function Rshift8(ByVal value As Long) As Long
    If value >= 0 Then
        Rshift8 = value \ &H100
    Else
        Rshift8 = ((value And &H7FFFFFFF) \ &H100) Or &H800000
    End If
End Function
