Attribute VB_Name = "modLabelSheet"
'==============================================================
' modLabelSheet
'
' Lays QR specimen labels out on a worksheet sized to the label stock, ready for
' a sheet-fed printer.
'
' TWO DESIGN RULES WORTH KNOWING BEFORE CHANGING ANYTHING HERE
'
' 1. A run is all-or-nothing. Every payload is built and validated before a
'    single shape is drawn. If one row is bad, nothing is printed and every
'    problem is reported at once. Printing the good rows and skipping the bad
'    ones produces a sheet whose labels no longer line up with the operator's
'    mental model of the list, and peeling label 7 onto tube 8 is precisely the
'    mix-up this system exists to prevent.
'
' 2. The output sheet is transient. It carries specimen identifiers, so it is
'    rebuilt from scratch on every run and can be purged with
'    ClearLabelOutput. It is not a record; the workbook and the audit log are.
'
' Depends on: modQREncode, modQRRender, modPayload, modConfig, modAudit,
'             modSelfTest
'==============================================================
Option Explicit

Public Const OUTPUT_SHEET_NAME As String = "QR Labels"

Public Type TLabelRequest
    Payload As String            ' text encoded into the symbol
    DisplayText As String        ' human-readable line printed under it
End Type

Public Type TLabelRunResult
    Ok As Boolean
    LabelCount As Long
    SheetCount As Long
    Message As String
End Type

'--------------------------------------------------------------
' Input
'--------------------------------------------------------------

' Builds label requests from a worksheet range.
'
' Expected columns, left to right:
'   1  case number            (required)
'   2  aliquot code           (optional, e.g. D1 for DNA aliquot 1)
'   3  copies                 (optional, defaults to 1)
'
' Anything beyond column 3 is ignored. That is deliberate: the range an operator
' selects will often sit next to columns holding names or dates of birth, and
' this routine must never reach into them. Only identifier columns are read.
'
' Returns the number of requests built. On any validation failure, outError
' describes every problem found and the function returns 0.
Public Function BuildRequestsFromRange(ByVal source As Range, _
                                       ByRef requests() As TLabelRequest, _
                                       ByRef outError As String) As Long
    Dim r As Long
    Dim caseNumber As String, aliquot As String
    Dim copies As Long
    Dim built As Long, capacity As Long
    Dim result As TPayloadResult
    Dim problems As String, problemCount As Long
    Dim rowCount As Long
    Dim copiesRaw As String
    Dim i As Long
    Dim maxLabels As Long

    outError = ""
    maxLabels = MaxLabelsPerRun()

    If source Is Nothing Then
        outError = "No range selected. Select the rows to label first."
        Exit Function
    End If

    rowCount = source.Rows.Count
    capacity = 64
    ReDim requests(0 To capacity - 1)

    For r = 1 To rowCount
        caseNumber = Trim$(CStr(CellText(source, r, 1)))
        aliquot = Trim$(CStr(CellText(source, r, 2)))
        copiesRaw = Trim$(CStr(CellText(source, r, 3)))

        ' Skip entirely blank rows so a selection with trailing blanks works.
        If Len(caseNumber) = 0 And Len(aliquot) = 0 And Len(copiesRaw) = 0 Then
            GoTo NextRow
        End If

        copies = 1
        If Len(copiesRaw) > 0 Then
            If IsNumeric(copiesRaw) Then
                copies = CLng(CDbl(copiesRaw))
            Else
                problemCount = problemCount + 1
                problems = problems & vbNewLine & "  row " & _
                    source.Rows(r).Row & ": copies value """ & copiesRaw & _
                    """ is not a number."
                GoTo NextRow
            End If
            If copies < 1 Then
                problemCount = problemCount + 1
                problems = problems & vbNewLine & "  row " & _
                    source.Rows(r).Row & ": copies must be at least 1."
                GoTo NextRow
            End If
        End If

        result = BuildPayload(caseNumber, aliquot)
        If Not result.Ok Then
            problemCount = problemCount + 1
            problems = problems & vbNewLine & "  row " & source.Rows(r).Row & _
                ": " & result.Message
            GoTo NextRow
        End If

        For i = 1 To copies
            If built >= capacity Then
                capacity = capacity * 2
                ReDim Preserve requests(0 To capacity - 1)
            End If
            requests(built).Payload = result.Payload
            requests(built).DisplayText = result.Payload
            built = built + 1

            If built > maxLabels Then
                outError = "This selection would produce more than " & _
                    maxLabels & " labels. Narrow the selection, or raise " & _
                    "MaxLabelsPerRun in the " & CONFIG_SHEET_NAME & " sheet " & _
                    "if a run this large is really intended."
                Exit Function
            End If
        Next i

NextRow:
    Next r

    If problemCount > 0 Then
        outError = "Nothing was printed. " & problemCount & _
            " problem(s) must be fixed first:" & problems & vbNewLine & _
            vbNewLine & "A label run is all-or-nothing on purpose: printing " & _
            "only the valid rows would shift every label out of step with " & _
            "your list."
        Exit Function
    End If

    If built = 0 Then
        outError = "The selected range contains no case numbers."
        Exit Function
    End If

    ReDim Preserve requests(0 To built - 1)
    BuildRequestsFromRange = built
End Function

' Reads a cell as text, tolerating a source range narrower than the column asked
' for and returning "" rather than raising.
Private Function CellText(ByVal source As Range, ByVal rowIndex As Long, _
                          ByVal colIndex As Long) As String
    If colIndex > source.Columns.Count Then Exit Function
    On Error Resume Next
    CellText = CStr(source.Cells(rowIndex, colIndex).Value)
    On Error GoTo 0
End Function

'--------------------------------------------------------------
' Layout
'--------------------------------------------------------------

' Draws every request onto the output sheet and returns what happened.
Public Function GenerateLabelSheet(ByRef requests() As TLabelRequest, _
                                   ByVal requestCount As Long) As TLabelRunResult
    Dim runResult As TLabelRunResult
    Dim ws As Worksheet
    Dim across As Long, down As Long, perSheet As Long
    Dim labelWpt As Double, labelHpt As Double
    Dim gapXpt As Double, gapYpt As Double
    Dim marginLpt As Double, marginTpt As Double
    Dim sheetHeightPt As Double
    Dim i As Long, indexOnSheet As Long, sheetIndex As Long
    Dim col As Long, row As Long
    Dim leftPt As Double, topPt As Double
    Dim textHeightPt As Double, symbolSizePt As Double
    Dim geom As TQrGeometry
    Dim shp As Shape
    Dim payloadList As String
    Dim prevScreenUpdating As Boolean
    Dim firstGeometryMessage As String

    If requestCount <= 0 Then
        runResult.Message = "Nothing to print."
        GenerateLabelSheet = runResult
        Exit Function
    End If

    ' The encoder must have proved itself in this session before we commit ink
    ' to a tube label.
    If RequireSelfTest() Then
        If Not SelfTestHasPassed() Then
            runResult.Message = "The encoder self-test has not passed in this " & _
                "session, so no labels were produced. Run the self-test from " & _
                "the QR Labels ribbon tab. If it fails, do not print labels " & _
                "-- see docs/VALIDATION.md."
            GenerateLabelSheet = runResult
            Exit Function
        End If
    End If

    across = LabelsAcross()
    down = LabelsDown()
    If across < 1 Or down < 1 Then
        runResult.Message = "LabelsAcross and LabelsDown must both be at " & _
            "least 1. Check the " & CONFIG_SHEET_NAME & " sheet."
        GenerateLabelSheet = runResult
        Exit Function
    End If
    perSheet = across * down

    labelWpt = MmToPoints(LabelWidthMm())
    labelHpt = MmToPoints(LabelHeightMm())
    gapXpt = MmToPoints(GapXMm())
    gapYpt = MmToPoints(GapYMm())
    marginLpt = MmToPoints(MarginLeftMm())
    marginTpt = MmToPoints(MarginTopMm())

    ' Reserve a text band at the bottom of each label, leaving a square for the
    ' symbol above it.
    If ShowHumanReadableText() Then
        textHeightPt = HumanReadableFontPt() * 1.45
    Else
        textHeightPt = 0
    End If

    symbolSizePt = labelHpt - textHeightPt
    If symbolSizePt > labelWpt Then symbolSizePt = labelWpt
    If symbolSizePt <= 0 Then
        runResult.Message = "The label is too short for a symbol plus text. " & _
            "Increase LabelHeightMm or reduce HumanReadableFontPt in the " & _
            CONFIG_SHEET_NAME & " sheet."
        GenerateLabelSheet = runResult
        Exit Function
    End If

    ' Check the geometry once up front against the longest payload, so an
    ' unscannable configuration is reported before any drawing happens.
    geom = PlanQrGeometry(LongestPayload(requests, requestCount), _
                          PointsToMm(symbolSizePt))
    If Not geom.Ok Then
        runResult.Message = geom.Message
        GenerateLabelSheet = runResult
        Exit Function
    End If

    prevScreenUpdating = Application.ScreenUpdating
    Application.ScreenUpdating = False

    On Error GoTo Failed

    Set ws = ResetOutputSheet()
    ConfigurePageSetup ws

    ' Vertical pitch between sheets, so overflow labels land on the next page.
    sheetHeightPt = marginTpt + down * labelHpt + (down - 1) * gapYpt + marginTpt

    For i = 0 To requestCount - 1
        sheetIndex = i \ perSheet
        indexOnSheet = i Mod perSheet
        row = indexOnSheet \ across
        col = indexOnSheet Mod across

        leftPt = marginLpt + col * (labelWpt + gapXpt)
        topPt = marginTpt + row * (labelHpt + gapYpt) + sheetIndex * sheetHeightPt

        ' Centre the symbol horizontally within the label.
        Set shp = DrawQrSymbol(ws, requests(i).Payload, _
                               leftPt + (labelWpt - symbolSizePt) / 2, _
                               topPt, symbolSizePt, geom)
        If shp Is Nothing Then
            If Len(firstGeometryMessage) = 0 Then
                firstGeometryMessage = geom.Message
            End If
            GoTo Failed
        End If

        If ShowHumanReadableText() Then
            DrawLabelText ws, requests(i).DisplayText, _
                          leftPt, topPt + symbolSizePt, labelWpt, textHeightPt
        End If

        If i < 40 Then
            If Len(payloadList) > 0 Then payloadList = payloadList & " "
            payloadList = payloadList & requests(i).Payload
        End If
    Next i

    If requestCount > 40 Then
        payloadList = payloadList & " ...(" & (requestCount - 40) & " more)"
    End If

    Application.ScreenUpdating = prevScreenUpdating

    runResult.Ok = True
    runResult.LabelCount = requestCount
    runResult.SheetCount = (requestCount + perSheet - 1) \ perSheet
    runResult.Message = requestCount & " label(s) laid out on " & _
        runResult.SheetCount & " sheet(s). Print a test sheet on plain paper " & _
        "and check alignment against the label stock before printing labels."

    ' An unlogged print is an unauditable print, so a failed log write demotes
    ' the whole run to a failure even though the shapes are on the sheet.
    If Not LogEvent("LAYOUT_SHEET", payloadList, requestCount, _
                    "v" & geom.Version & " ECC" & QREclName(ErrorCorrectionLevel()) & _
                    " module=" & Format$(geom.ModuleSizeMils, "0.0") & "mil") Then
        runResult.Ok = False
        runResult.Message = "Labels were laid out but the audit log could not " & _
            "be written, so this run is not auditable. Do not print. Fix " & _
            "AuditLogDirectory in the " & CONFIG_SHEET_NAME & " sheet and try " & _
            "again."
    End If

    GenerateLabelSheet = runResult
    Exit Function

Failed:
    Application.ScreenUpdating = prevScreenUpdating
    runResult.Ok = False
    If Len(firstGeometryMessage) > 0 Then
        runResult.Message = firstGeometryMessage
    ElseIf Err.Number <> 0 Then
        runResult.Message = "Label generation failed: " & Err.Description
    Else
        runResult.Message = "Label generation failed."
    End If
    GenerateLabelSheet = runResult
End Function

Private Function LongestPayload(ByRef requests() As TLabelRequest, _
                                ByVal requestCount As Long) As String
    Dim i As Long, best As String
    For i = 0 To requestCount - 1
        If Len(requests(i).Payload) > Len(best) Then best = requests(i).Payload
    Next i
    LongestPayload = best
End Function

'--------------------------------------------------------------
' Output sheet
'--------------------------------------------------------------

' Deletes and recreates the output sheet, so no shape from a previous run can
' survive onto a new label sheet.
Public Function ResetOutputSheet() As Worksheet
    Dim ws As Worksheet
    Dim prevAlerts As Boolean

    prevAlerts = Application.DisplayAlerts
    Application.DisplayAlerts = False

    On Error Resume Next
    ActiveWorkbook.Worksheets(OUTPUT_SHEET_NAME).Delete
    On Error GoTo 0

    Set ws = ActiveWorkbook.Worksheets.Add
    ws.Name = OUTPUT_SHEET_NAME

    Application.DisplayAlerts = prevAlerts

    ' Gridlines and headings must not print; a stray line through a quiet zone
    ' can stop a symbol scanning.
    ws.Cells.Interior.ColorIndex = xlNone
    Set ResetOutputSheet = ws
End Function

' Removes the label output sheet. Offered as an explicit action because the
' sheet holds specimen identifiers and there is no reason to keep it once the
' labels are printed.
Public Sub ClearLabelOutput()
    Dim prevAlerts As Boolean
    prevAlerts = Application.DisplayAlerts
    Application.DisplayAlerts = False
    On Error Resume Next
    ActiveWorkbook.Worksheets(OUTPUT_SHEET_NAME).Delete
    On Error GoTo 0
    Application.DisplayAlerts = prevAlerts
End Sub

Private Sub ConfigurePageSetup(ByVal ws As Worksheet)
    ' Margins are baked into the shape coordinates, so the page itself must add
    ' none. Any margin here would shift every label on the sheet.
    On Error Resume Next
    With ws.PageSetup
        .LeftMargin = 0
        .RightMargin = 0
        .TopMargin = 0
        .BottomMargin = 0
        .HeaderMargin = 0
        .FooterMargin = 0
        .CenterHorizontally = False
        .CenterVertically = False
        .Orientation = xlPortrait
        .Zoom = 100                    ' never scale: scaling resizes modules
        .PrintGridlines = False
        .PrintHeadings = False
        .CenterHeader = ""
        .CenterFooter = ""
    End With
    On Error GoTo 0
End Sub
