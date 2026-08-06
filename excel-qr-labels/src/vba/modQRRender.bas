Attribute VB_Name = "modQRRender"
'==============================================================
' modQRRender
'
' Draws a QR matrix onto a worksheet as vector shapes.
'
' WHY SHAPES AND NOT AN IMAGE
'   Rectangles stay sharp at whatever resolution the printer runs at, whereas a
'   bitmap has to be generated at some fixed DPI and resampled. It also means no
'   temporary image file is ever written, so there is no image of a specimen
'   identifier left in a temp directory for someone to find later. That removes a
'   whole category of residual-data problem rather than having to manage it.
'
' WHY THE MODULE-SIZE CHECK MATTERS
'   A QR symbol printed too small is not "slightly worse", it is unreadable, and
'   the failure shows up at the bench with a frozen tube in someone's hand. The
'   geometry helpers below compute the printed module size and refuse to draw
'   below the configured floor. Refusing to print is the safe failure; printing
'   a symbol nobody can scan is not.
'
' Depends on: modQREncode, modConfig
'==============================================================
Option Explicit

Public Const MM_PER_INCH As Double = 25.4
Public Const POINTS_PER_INCH As Double = 72#

Public Type TQrGeometry
    ModuleCount As Long          ' symbol modules per side, excluding quiet zone
    TotalModules As Long         ' including the quiet zone on both sides
    ModuleSizeMm As Double       ' printed size of one module
    ModuleSizeMils As Double     ' same, in thousandths of an inch
    SymbolSizeMm As Double       ' printed size of the whole symbol block
    Version As Long
    Mask As Long
    Ok As Boolean
    Message As String
End Type

Public Function MmToPoints(ByVal mm As Double) As Double
    MmToPoints = mm / MM_PER_INCH * POINTS_PER_INCH
End Function

Public Function PointsToMm(ByVal pt As Double) As Double
    PointsToMm = pt / POINTS_PER_INCH * MM_PER_INCH
End Function

'--------------------------------------------------------------
' Geometry
'--------------------------------------------------------------

' Works out whether `payload` can be printed legibly in a square of
' `availableMm`, and returns the resulting geometry.
'
' Call this before drawing anything. It encodes the payload (cheaply) to learn
' the symbol version, because a payload one character longer can push the symbol
' from 21 to 25 modules and shrink every module by 16%.
Public Function PlanQrGeometry(ByVal payload As String, _
                               ByVal availableMm As Double) As TQrGeometry
    Dim geom As TQrGeometry
    Dim version As Long
    Dim quiet As Long
    Dim minModuleMm As Double

    On Error GoTo EncodeFailed
    version = QRRequiredVersion(payload, ErrorCorrectionLevel())
    On Error GoTo 0

    quiet = QuietZoneModules()
    geom.Version = version
    geom.ModuleCount = QRModuleCount(version)
    geom.TotalModules = geom.ModuleCount + 2 * quiet
    geom.SymbolSizeMm = availableMm
    geom.ModuleSizeMm = availableMm / geom.TotalModules
    geom.ModuleSizeMils = geom.ModuleSizeMm / MM_PER_INCH * 1000#

    minModuleMm = MinModuleSizeMm()

    If availableMm <= 0 Then
        geom.Ok = False
        geom.Message = "No space available for a QR symbol. Check the label " & _
            "geometry in the " & CONFIG_SHEET_NAME & " sheet."
        PlanQrGeometry = geom
        Exit Function
    End If

    If geom.ModuleSizeMm < minModuleMm Then
        geom.Ok = False
        geom.Message = "Refusing to draw an unscannable symbol. Payload """ & _
            payload & """ needs QR version " & version & " (" & _
            geom.ModuleCount & " modules plus a " & quiet & "-module quiet " & _
            "zone), which in " & Format$(availableMm, "0.0") & " mm gives a " & _
            "module size of " & Format$(geom.ModuleSizeMils, "0.0") & " mil; " & _
            "the configured minimum is " & _
            Format$(minModuleMm / MM_PER_INCH * 1000#, "0.0") & " mil. " & _
            "Shorten the payload, use a larger label, or lower the error-" & _
            "correction level."
        PlanQrGeometry = geom
        Exit Function
    End If

    geom.Ok = True
    PlanQrGeometry = geom
    Exit Function

EncodeFailed:
    geom.Ok = False
    geom.Message = "Cannot encode """ & payload & """: " & Err.Description
    PlanQrGeometry = geom
End Function

' Smallest printed module we will accept, in millimetres. The default of 0.25 mm
' (about 10 mil) is the practical floor for handheld imagers reading a
' direct-thermal label; below it, read rates fall off sharply once a label is
' frosted or abraded. Sites with a validated scanner can lower this, but the
' validation study in docs/VALIDATION.md must be repeated if they do.
Public Function MinModuleSizeMm() As Double
    Dim raw As String
    raw = GetSetting("MinModuleSizeMm", "")
    If Len(raw) > 0 Then
        If IsNumeric(raw) Then
            If CDbl(raw) > 0 Then
                MinModuleSizeMm = CDbl(raw)
                Exit Function
            End If
        End If
    End If
    MinModuleSizeMm = 0.25
End Function

'--------------------------------------------------------------
' Drawing
'--------------------------------------------------------------

' Draws the symbol for `payload` into a square whose top-left corner is at
' (leftPt, topPt) and whose side is sizePt, all in points.
'
' Returns the grouped Shape, or Nothing if the symbol could not be drawn. The
' quiet zone is included inside sizePt, so the caller can position the square
' flush against label boundaries without extra arithmetic.
Public Function DrawQrSymbol(ByVal ws As Worksheet, ByVal payload As String, _
                             ByVal leftPt As Double, ByVal topPt As Double, _
                             ByVal sizePt As Double, _
                             ByRef outGeometry As TQrGeometry) As Shape
    Dim matrix() As Byte
    Dim version As Long, mask As Long
    Dim geom As TQrGeometry
    Dim quiet As Long, total As Long
    Dim modulePt As Double
    Dim originLeft As Double, originTop As Double
    Dim rects() As Long, rectCount As Long
    Dim i As Long
    Dim shp As Shape
    Dim names() As String
    Dim grp As Shape

    geom = PlanQrGeometry(payload, PointsToMm(sizePt))
    outGeometry = geom
    If Not geom.Ok Then Exit Function

    matrix = QREncode(payload, ErrorCorrectionLevel(), version, mask)
    outGeometry.Version = version
    outGeometry.Mask = mask

    quiet = QuietZoneModules()
    total = QRModuleCount(version) + 2 * quiet
    modulePt = sizePt / total
    originLeft = leftPt + quiet * modulePt
    originTop = topPt + quiet * modulePt

    rectCount = MergeDarkModules(matrix, rects)
    If rectCount = 0 Then Exit Function

    ReDim names(0 To rectCount - 1)

    For i = 0 To rectCount - 1
        ' rects holds (row, col, height, width) per entry.
        Set shp = ws.Shapes.AddShape(msoShapeRectangle, _
            originLeft + rects(i, 1) * modulePt, _
            originTop + rects(i, 0) * modulePt, _
            rects(i, 3) * modulePt, _
            rects(i, 2) * modulePt)
        With shp
            .Fill.Visible = msoTrue
            .Fill.ForeColor.RGB = 0                  ' black
            .Fill.Solid
            .Line.Visible = msoFalse
            ' Shapes must not move or resize when rows and columns change, or a
            ' later edit to the sheet would silently distort printed symbols.
            .Placement = xlFreeFloating
            .Name = "qr_" & Format$(i, "0000") & "_" & CStr(ws.Shapes.Count)
        End With
        names(i) = shp.Name
    Next i

    If rectCount = 1 Then
        Set grp = ws.Shapes(names(0))
    Else
        Set grp = ws.Shapes.Range(names).Group
    End If

    grp.Placement = xlFreeFloating
    Set DrawQrSymbol = grp
End Function

' Reduces the dark modules of `matrix` to a small set of rectangles.
'
' Drawing one shape per dark module would put several hundred shapes on a label
' and thousands on a sheet, which makes Excel crawl and bloats the file. Merging
' also removes the hairline seams that some PDF and print drivers render between
' exactly-abutting rectangles, which is a real cause of failed scans.
'
' The algorithm is a standard greedy sweep: from each unclaimed dark module,
' extend right while the row stays dark, then extend down while the whole span
' stays dark and unclaimed.
'
' `rects` receives a (0..count-1, 0..3) array of (row, col, height, width).
' Returns the number of rectangles.
Private Function MergeDarkModules(ByRef matrix() As Byte, _
                                  ByRef rects() As Long) As Long
    Dim n As Long
    Dim claimed() As Boolean
    Dim r As Long, c As Long, w As Long, h As Long
    Dim rr As Long, cc As Long
    Dim canExtend As Boolean
    Dim count As Long
    Dim capacity As Long

    n = UBound(matrix, 1) + 1
    ReDim claimed(0 To n - 1, 0 To n - 1)

    capacity = 64
    ReDim rects(0 To capacity - 1, 0 To 3)

    For r = 0 To n - 1
        For c = 0 To n - 1
            If matrix(r, c) = 1 And Not claimed(r, c) Then
                ' Extend right.
                w = 1
                Do While c + w < n
                    If matrix(r, c + w) <> 1 Then Exit Do
                    If claimed(r, c + w) Then Exit Do
                    w = w + 1
                Loop

                ' Extend down while the whole span is dark and unclaimed.
                h = 1
                Do While r + h < n
                    canExtend = True
                    For cc = c To c + w - 1
                        If matrix(r + h, cc) <> 1 Or claimed(r + h, cc) Then
                            canExtend = False
                            Exit For
                        End If
                    Next cc
                    If Not canExtend Then Exit Do
                    h = h + 1
                Loop

                For rr = r To r + h - 1
                    For cc = c To c + w - 1
                        claimed(rr, cc) = True
                    Next cc
                Next rr

                If count >= capacity Then
                    capacity = capacity * 2
                    ReDim Preserve rects(0 To capacity - 1, 0 To 3)
                End If
                rects(count, 0) = r
                rects(count, 1) = c
                rects(count, 2) = h
                rects(count, 3) = w
                count = count + 1
            End If
        Next c
    Next r

    MergeDarkModules = count
End Function

' Adds the human-readable identifier under a symbol.
'
' The text is not decoration. When a scanner fails -- dead battery, frosted
' label, unreadable symbol -- the only alternative to discarding the specimen is
' for a person to read the identifier and type it in. A label with only a QR
' symbol has no degraded mode.
Public Function DrawLabelText(ByVal ws As Worksheet, ByVal text As String, _
                              ByVal leftPt As Double, ByVal topPt As Double, _
                              ByVal widthPt As Double, _
                              ByVal heightPt As Double) As Shape
    Dim box As Shape

    Set box = ws.Shapes.AddTextbox(msoTextOrientationHorizontal, _
                                   leftPt, topPt, widthPt, heightPt)
    With box
        .Placement = xlFreeFloating
        .Line.Visible = msoFalse
        .Fill.Visible = msoFalse
        With .TextFrame2
            .MarginLeft = 0
            .MarginRight = 0
            .MarginTop = 0
            .MarginBottom = 0
            .WordWrap = msoFalse
            .AutoSize = msoAutoSizeNone
            .VerticalAnchor = msoAnchorTop
            With .TextRange
                .Text = text
                .ParagraphFormat.Alignment = msoAlignCenter
                .Font.Size = HumanReadableFontPt()
                .Font.Name = "Consolas"
                .Font.Bold = True
                .Font.Fill.ForeColor.RGB = 0
            End With
        End With
    End With

    Set DrawLabelText = box
End Function
