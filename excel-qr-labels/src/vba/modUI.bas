Attribute VB_Name = "modUI"
'==============================================================
' modUI
'
' Operator-facing entry points: the ribbon callbacks and the menu actions.
'
' Everything here is a thin shell. It gathers input, calls the modules that do
' the work, and reports what happened in plain language. Messages say what went
' wrong and what to do about it, because the person reading them is standing at a
' bench with a rack of tubes, not debugging VBA.
'
' Depends on: modLabelSheet, modZPL, modPayload, modConfig, modAudit, modSelfTest
'==============================================================
Option Explicit

Private Const APP_TITLE As String = "QR Specimen Labels"

'--------------------------------------------------------------
' Ribbon callbacks
'--------------------------------------------------------------

Public Sub OnGenerateLabels(Optional ByVal control As Object)
    GenerateLabelsFromSelection
End Sub

Public Sub OnPrintZpl(Optional ByVal control As Object)
    SendZplFromSelection
End Sub

Public Sub OnRunSelfTest(Optional ByVal control As Object)
    RunAllSelfTests
End Sub

Public Sub OnShowSettings(Optional ByVal control As Object)
    EnsureConfigSheet
End Sub

Public Sub OnClearOutput(Optional ByVal control As Object)
    ClearLabelOutput
    MsgBox "The label output sheet has been removed." & vbNewLine & vbNewLine & _
           "The specimen workbook and the audit log remain the records of " & _
           "this work; the label sheet was only a print rendering.", _
           vbInformation, APP_TITLE
End Sub

Public Sub OnVerifyScan(Optional ByVal control As Object)
    VerifyScannedLabel
End Sub

Public Sub OnCheckAuditLog(Optional ByVal control As Object)
    ShowAuditLogStatus
End Sub

'--------------------------------------------------------------
' Actions
'--------------------------------------------------------------

' Lays out labels for the current selection on a worksheet.
Public Sub GenerateLabelsFromSelection()
    Dim requests() As TLabelRequest
    Dim count As Long
    Dim errText As String
    Dim runResult As TLabelRunResult
    Dim source As Range

    If Not TryGetSelection(source) Then Exit Sub

    count = BuildRequestsFromRange(source, requests, errText)
    If count = 0 Then
        MsgBox errText, vbExclamation, APP_TITLE
        Exit Sub
    End If

    runResult = GenerateLabelSheet(requests, count)

    If runResult.Ok Then
        MsgBox runResult.Message & vbNewLine & vbNewLine & _
               "Before printing onto label stock:" & vbNewLine & _
               "  1. Print one sheet on plain paper." & vbNewLine & _
               "  2. Hold it against a sheet of labels to check alignment." & _
               vbNewLine & _
               "  3. Scan two or three symbols and confirm they read back the " & _
               "identifier exactly." & vbNewLine & vbNewLine & _
               "Printer scaling must be set to 100%, not ""fit to page"". " & _
               "Scaling changes the module size and can make every symbol on " & _
               "the sheet unreadable.", _
               vbInformation, APP_TITLE
    Else
        MsgBox runResult.Message, vbCritical, APP_TITLE
    End If
End Sub

' Builds ZPL for the current selection and sends it to the configured printer.
Public Sub SendZplFromSelection()
    Dim requests() As TLabelRequest
    Dim count As Long
    Dim errText As String
    Dim zplResult As TZplResult
    Dim source As Range
    Dim sendError As String
    Dim payloadList As String
    Dim i As Long
    Dim answer As VbMsgBoxResult

    If Not TryGetSelection(source) Then Exit Sub

    If RequireSelfTest() Then
        If Not SelfTestHasPassed() Then
            MsgBox "The encoder self-test has not passed in this session, so " & _
                   "nothing was sent to the printer." & vbNewLine & vbNewLine & _
                   "Run ""Run self-test"" from this ribbon tab first.", _
                   vbCritical, APP_TITLE
            Exit Sub
        End If
    End If

    count = BuildRequestsFromRange(source, requests, errText)
    If count = 0 Then
        MsgBox errText, vbExclamation, APP_TITLE
        Exit Sub
    End If

    zplResult = BuildZplBatch(requests, count)
    If Not zplResult.Ok Then
        MsgBox zplResult.Message, vbCritical, APP_TITLE
        Exit Sub
    End If

    ' Printing is not reversible: once a label is on a tube, correcting it means
    ' relabelling, which is itself a mislabelling risk. Confirm the count first.
    answer = MsgBox("Send " & count & " label(s) to """ & ZplPrinterPort() & _
                    """?" & vbNewLine & vbNewLine & _
                    "First identifier: " & requests(0).Payload & vbNewLine & _
                    "Last identifier:  " & requests(count - 1).Payload, _
                    vbYesNo + vbQuestion, APP_TITLE)
    If answer <> vbYes Then Exit Sub

    If Not SendZplToPort(zplResult.Zpl, sendError) Then
        MsgBox sendError, vbCritical, APP_TITLE
        LogEvent "PRINT_ZPL_FAIL", "", count, sendError
        Exit Sub
    End If

    For i = 0 To count - 1
        If i >= 40 Then Exit For
        If Len(payloadList) > 0 Then payloadList = payloadList & " "
        payloadList = payloadList & requests(i).Payload
    Next i
    If count > 40 Then payloadList = payloadList & " ...(" & (count - 40) & " more)"

    If Not LogEvent("PRINT_ZPL", payloadList, count, ZplPrinterPort()) Then
        MsgBox count & " label(s) were sent to the printer, but the audit log " & _
               "could not be written." & vbNewLine & vbNewLine & _
               "Record this batch manually and fix AuditLogDirectory in the " & _
               CONFIG_SHEET_NAME & " sheet before the next run. An unlogged " & _
               "print cannot be reconstructed later.", _
               vbExclamation, APP_TITLE
        Exit Sub
    End If

    MsgBox count & " label(s) sent." & vbNewLine & vbNewLine & _
           "Scan the first and last label of the batch and confirm each reads " & _
           "back its identifier before applying any of them to tubes.", _
           vbInformation, APP_TITLE
End Sub

' Checks a scanned symbol against what the operator expected.
'
' This is the bench-side verification step, and it is the only check that
' actually proves a printed label is readable by the scanner that will be used
' on it. The encoder self-test proves the bits are right; only a real scan
' proves the print, the label stock and the scanner agree.
Public Sub VerifyScannedLabel()
    Dim scanned As String, expected As String
    Dim detail As String

    scanned = InputBox( _
        "Scan a printed label into this box (do not type it)." & vbNewLine & _
        vbNewLine & _
        "The scanner should fill the box and confirm automatically.", _
        APP_TITLE)
    If Len(Trim$(scanned)) = 0 Then Exit Sub
    scanned = Trim$(scanned)

    expected = Trim$(InputBox( _
        "Now type the identifier this label should carry." & vbNewLine & _
        vbNewLine & _
        "Leave blank to only check the label's own check character.", _
        APP_TITLE))

    If AppendCheckCharacter() Then
        If Not VerifyCheckCharacter(scanned) Then
            MsgBox "FAILED." & vbNewLine & vbNewLine & _
                   "The scanned value """ & scanned & """ does not carry a " & _
                   "valid check character. It was either misread by the " & _
                   "scanner or not produced by this add-in." & vbNewLine & _
                   vbNewLine & "Do not use this label.", _
                   vbCritical, APP_TITLE
            LogSingle "VERIFY_FAIL", scanned, "check character invalid"
            Exit Sub
        End If
        detail = "check character valid"
    End If

    If Len(expected) > 0 Then
        If NormaliseIdentifier(scanned) <> NormaliseIdentifier(expected) Then
            MsgBox "FAILED." & vbNewLine & vbNewLine & _
                   "Scanned:  " & scanned & vbNewLine & _
                   "Expected: " & expected & vbNewLine & vbNewLine & _
                   "These do not match. Quarantine the printed sheet and " & _
                   "check the source range before printing again.", _
                   vbCritical, APP_TITLE
            LogSingle "VERIFY_FAIL", scanned, "expected " & expected
            Exit Sub
        End If
        detail = detail & IIf(Len(detail) > 0, ", ", "") & "matches expected"
    End If

    MsgBox "PASSED." & vbNewLine & vbNewLine & _
           "Scanned: " & scanned & vbNewLine & _
           IIf(Len(detail) > 0, detail & ".", ""), _
           vbInformation, APP_TITLE
    LogSingle "VERIFY_PASS", scanned, detail
End Sub

' Reports where the audit log is, whether it can be written, and whether its
' hash chain still verifies.
Public Sub ShowAuditLogStatus()
    Dim path As String
    Dim brokenAt As Long, lineCount As Long
    Dim message As String

    path = CurrentLogPath()
    If Len(path) = 0 Then
        MsgBox "No audit log directory is available." & vbNewLine & vbNewLine & _
               "AuditLogDirectory in the " & CONFIG_SHEET_NAME & " sheet is " & _
               "either unset or points at a directory that does not exist. " & _
               "Label runs will refuse to complete until this is fixed, " & _
               "because an unlogged print is not auditable.", _
               vbCritical, APP_TITLE
        Exit Sub
    End If

    message = "Audit log: " & path & vbNewLine & vbNewLine

    If Not AuditLogIsWritable() Then
        MsgBox message & "The log CANNOT be written." & vbNewLine & vbNewLine & _
               "Check that the directory exists and that your account may " & _
               "append to it.", vbCritical, APP_TITLE
        Exit Sub
    End If

    brokenAt = VerifyLogChain(path, lineCount)

    If brokenAt = -1 Then
        message = message & "The log file does not exist yet."
    ElseIf brokenAt = 0 Then
        message = message & lineCount & " entries; the hash chain verifies." & _
            vbNewLine & vbNewLine & _
            "Note: the chain is tamper-EVIDENT, not tamper-proof. It uses " & _
            "CRC32, which is not a cryptographic hash, and anyone who can " & _
            "write the file could recompute it. Filesystem permissions and " & _
            "shipping the log to a write-once store are what actually " & _
            "protect it."
    Else
        message = message & "The hash chain BREAKS at entry " & brokenAt & _
            " of " & lineCount & "." & vbNewLine & vbNewLine & _
            "The file has been edited or truncated since it was written. " & _
            "Preserve a copy and report this through your incident-response " & _
            "process before continuing."
    End If

    MsgBox message, IIf(brokenAt > 0, vbCritical, vbInformation), APP_TITLE
End Sub

'--------------------------------------------------------------
' Helpers
'--------------------------------------------------------------

Private Function TryGetSelection(ByRef source As Range) As Boolean
    On Error Resume Next
    Set source = Selection
    On Error GoTo 0

    If source Is Nothing Then
        MsgBox "Select the rows to label first." & vbNewLine & vbNewLine & _
               "Expected columns, left to right:" & vbNewLine & _
               "  1. case number (required)" & vbNewLine & _
               "  2. aliquot code, e.g. D1 or R1 (optional)" & vbNewLine & _
               "  3. copies (optional, defaults to 1)" & vbNewLine & vbNewLine & _
               "Only those three columns are read. Columns holding names, " & _
               "dates of birth or record numbers are never touched.", _
               vbExclamation, APP_TITLE
        Exit Function
    End If

    TryGetSelection = True
End Function
