Attribute VB_Name = "modConfig"
'==============================================================
' modConfig
'
' Settings for the label add-in, stored as key/value rows on a worksheet inside
' the add-in itself so a site can adjust label geometry and printer behaviour
' without touching code.
'
' Settings live in the ADD-IN, not in the operator's data workbook. That keeps
' the workbook that holds PHI free of add-in state, so it can be handled purely
' as a clinical record, and it stops a copied workbook from silently carrying a
' different label geometry to another bench.
'
' Every accessor returns a documented default when the sheet or key is missing,
' so a fresh install works before anyone opens the settings sheet.
'
' Depends on: nothing
'==============================================================
Option Explicit

Public Const CONFIG_SHEET_NAME As String = "QRLabelConfig"

' Defaults. Geometry defaults describe a 0.5 in square cryo label on a
' letter-size sheet of 20 x 2 labels; see docs/LABEL-GEOMETRY.md for how these
' numbers were chosen and why the module size matters.
Private Const DEF_LABEL_WIDTH_MM As Double = 12.7        ' 0.5 in
Private Const DEF_LABEL_HEIGHT_MM As Double = 12.7       ' 0.5 in
Private Const DEF_LABELS_ACROSS As Long = 4
Private Const DEF_LABELS_DOWN As Long = 15
Private Const DEF_MARGIN_LEFT_MM As Double = 8#
Private Const DEF_MARGIN_TOP_MM As Double = 12#
Private Const DEF_GAP_X_MM As Double = 3.2
Private Const DEF_GAP_Y_MM As Double = 3.2
Private Const DEF_QUIET_ZONE As Long = 4
Private Const DEF_ECL As String = "Q"
Private Const DEF_APPEND_CHECK As Boolean = True
Private Const DEF_SHOW_TEXT As Boolean = True
Private Const DEF_TEXT_FONT_PT As Double = 4.5
Private Const DEF_MAX_LABELS As Long = 500
Private Const DEF_REQUIRE_SELFTEST As Boolean = True
Private Const DEF_PRINT_MODE As String = "SHEET"

'--------------------------------------------------------------
' Typed accessors
'--------------------------------------------------------------

Public Function LabelWidthMm() As Double
    LabelWidthMm = GetSettingDouble("LabelWidthMm", DEF_LABEL_WIDTH_MM)
End Function

Public Function LabelHeightMm() As Double
    LabelHeightMm = GetSettingDouble("LabelHeightMm", DEF_LABEL_HEIGHT_MM)
End Function

Public Function LabelsAcross() As Long
    LabelsAcross = GetSettingLong("LabelsAcross", DEF_LABELS_ACROSS)
End Function

Public Function LabelsDown() As Long
    LabelsDown = GetSettingLong("LabelsDown", DEF_LABELS_DOWN)
End Function

Public Function MarginLeftMm() As Double
    MarginLeftMm = GetSettingDouble("MarginLeftMm", DEF_MARGIN_LEFT_MM)
End Function

Public Function MarginTopMm() As Double
    MarginTopMm = GetSettingDouble("MarginTopMm", DEF_MARGIN_TOP_MM)
End Function

Public Function GapXMm() As Double
    GapXMm = GetSettingDouble("GapXMm", DEF_GAP_X_MM)
End Function

Public Function GapYMm() As Double
    GapYMm = GetSettingDouble("GapYMm", DEF_GAP_Y_MM)
End Function

Public Function QuietZoneModules() As Long
    Dim v As Long
    v = GetSettingLong("QuietZoneModules", DEF_QUIET_ZONE)
    ' The standard requires four modules. Allowing less is a common cause of
    ' labels that scan on the bench and fail on the analyser, so clamp it.
    If v < DEF_QUIET_ZONE Then v = DEF_QUIET_ZONE
    QuietZoneModules = v
End Function

' Error-correction level as an ECL_* constant. Level Q (25% recovery) is the
' default because cryo labels get frosted, abraded and written on.
Public Function ErrorCorrectionLevel() As Long
    Select Case UCase$(Trim$(GetSetting("ErrorCorrectionLevel", DEF_ECL)))
        Case "L": ErrorCorrectionLevel = ECL_L
        Case "M": ErrorCorrectionLevel = ECL_M
        Case "H": ErrorCorrectionLevel = ECL_H
        Case Else: ErrorCorrectionLevel = ECL_Q
    End Select
End Function

Public Function AppendCheckCharacter() As Boolean
    AppendCheckCharacter = GetSettingBool("AppendCheckCharacter", DEF_APPEND_CHECK)
End Function

Public Function ShowHumanReadableText() As Boolean
    ShowHumanReadableText = GetSettingBool("ShowHumanReadableText", DEF_SHOW_TEXT)
End Function

Public Function HumanReadableFontPt() As Double
    HumanReadableFontPt = GetSettingDouble("HumanReadableFontPt", DEF_TEXT_FONT_PT)
End Function

' Upper bound on labels produced in one run. A guard against a mis-selected
' range turning into a thousand-label print job, and against an audit entry that
' claims far more work than actually happened.
Public Function MaxLabelsPerRun() As Long
    MaxLabelsPerRun = GetSettingLong("MaxLabelsPerRun", DEF_MAX_LABELS)
End Function

' When True, label generation refuses to run until the encoder self-test has
' passed in this Excel session. Leave this on: it is what stops a corrupted or
' half-imported module from printing symbols that scan as the wrong specimen.
Public Function RequireSelfTest() As Boolean
    RequireSelfTest = GetSettingBool("RequireSelfTest", DEF_REQUIRE_SELFTEST)
End Function

' "SHEET" lays labels out on a worksheet for a sheet-fed printer.
' "ZPL" emits ZPL for a direct-thermal or thermal-transfer label printer.
Public Function PrintMode() As String
    Dim v As String
    v = UCase$(Trim$(GetSetting("PrintMode", DEF_PRINT_MODE)))
    If v <> "ZPL" Then v = "SHEET"
    PrintMode = v
End Function

' Directory for the audit log. Empty means "next to the add-in", which is only
' appropriate for a single-user install; a shared install must point this at a
' directory the operator can append to but not rewrite. See
' docs/HIPAA-COMPLIANCE.md, "Audit controls".
Public Function AuditLogDirectory() As String
    AuditLogDirectory = Trim$(GetSetting("AuditLogDirectory", ""))
End Function

' Target printer for ZPL output: either a UNC share such as \\print\zebra1 or a
' local port such as LPT1. Only used when PrintMode is "ZPL".
Public Function ZplPrinterPort() As String
    ZplPrinterPort = Trim$(GetSetting("ZplPrinterPort", ""))
End Function

' Millimetres per ZPL dot: 203 dpi printers use 0.125, 300 dpi use 0.0847.
Public Function ZplDotsPerMm() As Double
    ZplDotsPerMm = GetSettingDouble("ZplDotsPerMm", 8#)
End Function

' Identifies the operator for audit entries. The operating-system account name
' is used in preference to Excel's UserName, which any user can edit in the
' Options dialog and therefore cannot be relied on. Unique identification
' (45 CFR 164.312(a)(2)(i)) depends on each person having their own OS account;
' shared logins defeat this field entirely.
Public Function OperatorId() As String
    Dim osUser As String
    osUser = Trim$(Environ$("USERNAME"))
    If Len(osUser) = 0 Then osUser = Trim$(Environ$("USER"))     ' macOS, Linux
    If Len(osUser) = 0 Then osUser = "UNKNOWN"
    OperatorId = osUser
End Function

' The Excel-level display name, recorded alongside OperatorId so a mismatch
' between the two is visible to whoever reviews the log.
Public Function OperatorDisplayName() As String
    On Error Resume Next
    OperatorDisplayName = Trim$(Application.UserName)
    On Error GoTo 0
End Function

Public Function MachineName() As String
    Dim m As String
    m = Trim$(Environ$("COMPUTERNAME"))
    If Len(m) = 0 Then m = Trim$(Environ$("HOSTNAME"))
    If Len(m) = 0 Then m = "UNKNOWN"
    MachineName = m
End Function

'--------------------------------------------------------------
' Raw settings access
'--------------------------------------------------------------

Public Function GetSetting(ByVal key As String, _
                           ByVal defaultValue As String) As String
    Dim ws As Worksheet, found As Range
    Dim result As String

    Set ws = ConfigSheet(False)
    If ws Is Nothing Then
        GetSetting = defaultValue
        Exit Function
    End If

    On Error Resume Next
    Set found = ws.Columns(1).Find(What:=key, LookIn:=xlValues, _
                                   LookAt:=xlWhole, MatchCase:=False)
    On Error GoTo 0

    If found Is Nothing Then
        GetSetting = defaultValue
    Else
        result = Trim$(CStr(ws.Cells(found.Row, 2).Value))
        If Len(result) = 0 Then
            GetSetting = defaultValue
        Else
            GetSetting = result
        End If
    End If
End Function

Private Function GetSettingDouble(ByVal key As String, _
                                  ByVal defaultValue As Double) As Double
    Dim raw As String
    raw = GetSetting(key, "")
    If Len(raw) = 0 Then
        GetSettingDouble = defaultValue
    ElseIf IsNumeric(raw) Then
        GetSettingDouble = CDbl(raw)
    Else
        GetSettingDouble = defaultValue
    End If
End Function

Private Function GetSettingLong(ByVal key As String, _
                                ByVal defaultValue As Long) As Long
    Dim raw As String
    raw = GetSetting(key, "")
    If Len(raw) = 0 Then
        GetSettingLong = defaultValue
    ElseIf IsNumeric(raw) Then
        GetSettingLong = CLng(CDbl(raw))
    Else
        GetSettingLong = defaultValue
    End If
End Function

Private Function GetSettingBool(ByVal key As String, _
                                ByVal defaultValue As Boolean) As Boolean
    Dim raw As String
    raw = UCase$(GetSetting(key, ""))
    Select Case raw
        Case "TRUE", "YES", "Y", "1", "ON"
            GetSettingBool = True
        Case "FALSE", "NO", "N", "0", "OFF"
            GetSettingBool = False
        Case Else
            GetSettingBool = defaultValue
    End Select
End Function

' Returns the config worksheet, optionally creating it. Returns Nothing when the
' sheet is absent and create is False.
Public Function ConfigSheet(ByVal create As Boolean) As Worksheet
    Dim ws As Worksheet

    On Error Resume Next
    Set ws = ThisWorkbook.Worksheets(CONFIG_SHEET_NAME)
    On Error GoTo 0

    If ws Is Nothing And create Then
        Set ws = ThisWorkbook.Worksheets.Add
        ws.Name = CONFIG_SHEET_NAME
        WriteDefaultSettings ws
    End If

    Set ConfigSheet = ws
End Function

' Creates the settings sheet with every key, its default and a description, so
' the sheet itself documents what can be changed.
Public Sub EnsureConfigSheet()
    Dim ws As Worksheet
    Set ws = ConfigSheet(True)
    ws.Visible = xlSheetVisible
    ws.Activate
End Sub

Private Sub WriteDefaultSettings(ByRef ws As Worksheet)
    Dim rows As Variant
    Dim i As Long

    rows = Array( _
        Array("Key", "Value", "Notes"), _
        Array("LabelWidthMm", DEF_LABEL_WIDTH_MM, _
              "Printable label width in millimetres."), _
        Array("LabelHeightMm", DEF_LABEL_HEIGHT_MM, _
              "Printable label height in millimetres."), _
        Array("LabelsAcross", DEF_LABELS_ACROSS, _
              "Labels per row on the sheet."), _
        Array("LabelsDown", DEF_LABELS_DOWN, _
              "Label rows per sheet."), _
        Array("MarginLeftMm", DEF_MARGIN_LEFT_MM, _
              "Distance from paper edge to the first label."), _
        Array("MarginTopMm", DEF_MARGIN_TOP_MM, _
              "Distance from paper top to the first label."), _
        Array("GapXMm", DEF_GAP_X_MM, _
              "Horizontal gap between labels."), _
        Array("GapYMm", DEF_GAP_Y_MM, _
              "Vertical gap between labels."), _
        Array("QuietZoneModules", DEF_QUIET_ZONE, _
              "Light margin around the symbol, in modules. Minimum 4; " & _
              "smaller values are clamped."), _
        Array("ErrorCorrectionLevel", DEF_ECL, _
              "L, M, Q or H. Q recovers ~25% and suits frosted cryo labels."), _
        Array("AppendCheckCharacter", DEF_APPEND_CHECK, _
              "Append an ISO 7064 MOD 37,36 check character to each payload."), _
        Array("ShowHumanReadableText", DEF_SHOW_TEXT, _
              "Print the identifier as text as well as a symbol. Required " & _
              "for manual fallback when a scanner fails."), _
        Array("HumanReadableFontPt", DEF_TEXT_FONT_PT, _
              "Font size for the printed identifier."), _
        Array("MaxLabelsPerRun", DEF_MAX_LABELS, _
              "Refuse runs larger than this."), _
        Array("RequireSelfTest", DEF_REQUIRE_SELFTEST, _
              "Refuse to generate labels until the encoder self-test passes " & _
              "in this session. Leave this on."), _
        Array("PrintMode", DEF_PRINT_MODE, _
              "SHEET for sheet-fed labels, ZPL for a Zebra-type printer."), _
        Array("ZplPrinterPort", "", _
              "UNC share or local port for ZPL output, e.g. \\print\zebra1."), _
        Array("ZplDotsPerMm", 8#, _
              "8 for a 203 dpi printer, 11.8 for 300 dpi."), _
        Array("AuditLogDirectory", "", _
              "Directory for the audit log. Empty means the add-in's own " & _
              "folder, which is only appropriate for a single-user install.") _
    )

    For i = LBound(rows) To UBound(rows)
        ws.Cells(i + 1, 1).Value = rows(i)(0)
        ws.Cells(i + 1, 2).Value = rows(i)(1)
        ws.Cells(i + 1, 3).Value = rows(i)(2)
    Next i

    ws.Rows(1).Font.Bold = True
    ws.Columns(1).ColumnWidth = 26
    ws.Columns(2).ColumnWidth = 16
    ws.Columns(3).ColumnWidth = 70
    ws.Columns(3).WrapText = True
End Sub
