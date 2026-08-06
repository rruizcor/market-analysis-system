Attribute VB_Name = "modZPL"
'==============================================================
' modZPL
'
' Emits ZPL II for direct-thermal and thermal-transfer label printers (Zebra and
' compatibles), which is what most molecular labs actually use for cryo tube
' labels.
'
' WHY THIS SENDS A BITMAP AND NOT ^BQ
'   ZPL has a native QR command (^BQ) that would let the printer encode the
'   payload itself, which is less code. This module deliberately does not use it.
'   The symbol printed onto a tube should be the symbol this system validated --
'   the encoder in modQREncode, pinned by modSelfTest against frozen vectors. If
'   the printer encodes instead, the printed symbol depends on that printer's
'   firmware, its version, and its own mode and mask choices, none of which are
'   covered by our validation and all of which can change when a printer is
'   swapped or updated. So the validated matrix is rasterised here and sent as a
'   ^GF graphic field. It costs a few hundred bytes per label and makes the
'   printed output a known quantity.
'
' HIPAA NOTE ON THE PRINT PATH
'   ZPL sent to a printer contains the specimen identifier in clear text. Over a
'   network share it crosses the network in clear, and many print servers and
'   printers retain jobs on internal storage. Prefer a directly attached label
'   printer. If a shared printer is unavoidable, the print path is part of the
'   system that must be covered by the risk analysis: disable job retention,
'   restrict the queue, and clear printer storage before the device is returned,
'   serviced or disposed of. See docs/HIPAA-COMPLIANCE.md, "The print path".
'
' Depends on: modQREncode, modQRRender, modConfig, modPayload
'==============================================================
Option Explicit

Public Type TZplResult
    Ok As Boolean
    Zpl As String
    LabelCount As Long
    Message As String
End Type

'--------------------------------------------------------------
' ZPL generation
'--------------------------------------------------------------

' Builds ZPL for a batch of payloads, one label per payload.
Public Function BuildZplBatch(ByRef requests() As TLabelRequest, _
                              ByVal requestCount As Long) As TZplResult
    Dim result As TZplResult
    Dim sb As String
    Dim i As Long
    Dim one As TZplResult

    If requestCount <= 0 Then
        result.Message = "Nothing to print."
        BuildZplBatch = result
        Exit Function
    End If

    For i = 0 To requestCount - 1
        one = BuildZplLabel(requests(i).Payload, requests(i).DisplayText)
        If Not one.Ok Then
            result.Message = "Label " & (i + 1) & " of " & requestCount & _
                " could not be built, so nothing was sent: " & one.Message
            BuildZplBatch = result
            Exit Function
        End If
        sb = sb & one.Zpl
    Next i

    result.Ok = True
    result.Zpl = sb
    result.LabelCount = requestCount
    result.Message = requestCount & " label(s) of ZPL generated."
    BuildZplBatch = result
End Function

' Builds ZPL for one label: a QR graphic field plus the human-readable line.
Public Function BuildZplLabel(ByVal payload As String, _
                              ByVal displayText As String) As TZplResult
    Dim result As TZplResult
    Dim matrix() As Byte
    Dim version As Long, mask As Long
    Dim geom As TQrGeometry
    Dim quiet As Long, totalModules As Long
    Dim dotsPerMm As Double
    Dim labelWdots As Long, labelHdots As Long
    Dim symbolMm As Double, textHeightMm As Double
    Dim dotsPerModule As Long
    Dim widthDots As Long, bytesPerRow As Long, totalBytes As Long
    Dim hexData As String
    Dim symbolLeftDots As Long, symbolTopDots As Long
    Dim textTopDots As Long, textHeightDots As Long
    Dim validation As TPayloadResult
    Dim sb As String

    validation = ValidatePayload(payload)
    If Not validation.Ok Then
        result.Message = validation.Message
        BuildZplLabel = result
        Exit Function
    End If

    dotsPerMm = ZplDotsPerMm()
    If dotsPerMm <= 0 Then
        result.Message = "ZplDotsPerMm must be greater than zero. Use 8 for a " & _
            "203 dpi printer or 11.8 for 300 dpi."
        BuildZplLabel = result
        Exit Function
    End If

    If ShowHumanReadableText() Then
        textHeightMm = PointsToMm(HumanReadableFontPt() * 1.45)
    Else
        textHeightMm = 0
    End If

    symbolMm = LabelHeightMm() - textHeightMm
    If symbolMm > LabelWidthMm() Then symbolMm = LabelWidthMm()

    geom = PlanQrGeometry(payload, symbolMm)
    If Not geom.Ok Then
        result.Message = geom.Message
        BuildZplLabel = result
        Exit Function
    End If

    matrix = QREncode(payload, ErrorCorrectionLevel(), version, mask)
    quiet = QuietZoneModules()
    totalModules = QRModuleCount(version) + 2 * quiet

    ' A module must be a whole number of dots, or the printer will round some
    ' modules up and others down and the symbol will not decode reliably. Round
    ' down to keep the symbol inside the label, then check it is still legible.
    dotsPerModule = Int(symbolMm * dotsPerMm / totalModules)
    If dotsPerModule < 2 Then
        result.Message = "At " & Format$(dotsPerMm * 25.4, "0") & " dpi, a " & _
            totalModules & "-module symbol in " & Format$(symbolMm, "0.0") & _
            " mm gives " & dotsPerModule & " dot(s) per module. Two dots is " & _
            "the practical minimum for a thermal printer. Use a larger label, " & _
            "a 300 dpi printer, or a shorter payload."
        BuildZplLabel = result
        Exit Function
    End If

    widthDots = totalModules * dotsPerModule
    bytesPerRow = (widthDots + 7) \ 8
    totalBytes = bytesPerRow * widthDots

    hexData = MatrixToZplHex(matrix, quiet, dotsPerModule, bytesPerRow)

    labelWdots = CLng(LabelWidthMm() * dotsPerMm)
    labelHdots = CLng(LabelHeightMm() * dotsPerMm)
    symbolLeftDots = (labelWdots - widthDots) \ 2
    If symbolLeftDots < 0 Then symbolLeftDots = 0
    symbolTopDots = 0
    textTopDots = widthDots
    textHeightDots = CLng(textHeightMm * dotsPerMm)

    sb = "^XA" & vbCrLf
    sb = sb & "^PW" & labelWdots & vbCrLf                  ' print width
    sb = sb & "^LL" & labelHdots & vbCrLf                  ' label length
    sb = sb & "^LH0,0" & vbCrLf                            ' label home
    sb = sb & "^MTT" & vbCrLf                              ' thermal transfer
    sb = sb & "^FO" & symbolLeftDots & "," & symbolTopDots & vbCrLf
    sb = sb & "^GFA," & totalBytes & "," & totalBytes & "," & bytesPerRow & _
              "," & hexData & vbCrLf
    sb = sb & "^FS" & vbCrLf

    If ShowHumanReadableText() And textHeightDots > 0 Then
        ' ^A0N,h,w selects the scalable font; ^FB centres it across the label.
        sb = sb & "^FO0," & textTopDots & vbCrLf
        sb = sb & "^A0N," & textHeightDots & "," & (textHeightDots \ 2) & vbCrLf
        sb = sb & "^FB" & labelWdots & ",1,0,C,0" & vbCrLf
        sb = sb & "^FD" & EscapeZplText(displayText) & "^FS" & vbCrLf
    End If

    sb = sb & "^PQ1" & vbCrLf                              ' one copy
    sb = sb & "^XZ" & vbCrLf

    result.Ok = True
    result.Zpl = sb
    result.LabelCount = 1
    result.Message = "ZPL built: v" & version & ", " & dotsPerModule & _
                     " dots per module."
    BuildZplLabel = result
End Function

' Rasterises the matrix (with quiet zone) into ^GFA ASCII-hex rows.
'
' Each module becomes a dotsPerModule x dotsPerModule block of dots. Rows are
' padded to whole bytes because ZPL graphic fields are byte-aligned per row.
Private Function MatrixToZplHex(ByRef matrix() As Byte, ByVal quiet As Long, _
                                ByVal dotsPerModule As Long, _
                                ByVal bytesPerRow As Long) As String
    Dim n As Long, totalModules As Long
    Dim moduleRow As Long, repeat As Long
    Dim rowBytes() As Byte
    Dim b As Long, bitInByte As Long
    Dim col As Long, moduleCol As Long, d As Long
    Dim dotX As Long
    Dim rowHex As String
    Dim sb As String
    Dim isDark As Boolean

    n = UBound(matrix, 1) + 1
    totalModules = n + 2 * quiet

    For moduleRow = 0 To totalModules - 1
        ReDim rowBytes(0 To bytesPerRow - 1)

        dotX = 0
        For moduleCol = 0 To totalModules - 1
            isDark = False
            If moduleRow >= quiet And moduleRow < quiet + n _
               And moduleCol >= quiet And moduleCol < quiet + n Then
                isDark = (matrix(moduleRow - quiet, moduleCol - quiet) = 1)
            End If

            For d = 0 To dotsPerModule - 1
                If isDark Then
                    b = dotX \ 8
                    bitInByte = 7 - (dotX Mod 8)
                    rowBytes(b) = rowBytes(b) Or CByte(2 ^ bitInByte)
                End If
                dotX = dotX + 1
            Next d
        Next moduleCol

        rowHex = ""
        For b = 0 To bytesPerRow - 1
            rowHex = rowHex & Right$("0" & Hex$(rowBytes(b)), 2)
        Next b

        ' Repeat the row so each module is square.
        For repeat = 1 To dotsPerModule
            sb = sb & rowHex
        Next repeat
    Next moduleRow

    MatrixToZplHex = sb
End Function

' Escapes the ZPL control characters so an identifier cannot terminate a field
' or inject a command. Payloads are already restricted to A-Z, 0-9, "-" and "."
' by modPayload, so this is defence in depth rather than the primary control.
Private Function EscapeZplText(ByVal text As String) As String
    Dim s As String
    s = CStr(text)
    s = Replace(s, "\", " ")
    s = Replace(s, "^", " ")
    s = Replace(s, "~", " ")
    s = Replace(s, vbCr, " ")
    s = Replace(s, vbLf, " ")
    EscapeZplText = s
End Function

'--------------------------------------------------------------
' Output
'--------------------------------------------------------------

' Writes ZPL to the configured printer port or share.
'
' Returns True on success. On Windows this works for a shared queue that accepts
' raw pass-through and for local ports such as LPT1. It cannot drive a printer
' that is only reachable through a Windows driver that rewrites the data stream.
Public Function SendZplToPort(ByVal zpl As String, ByRef outError As String) As Boolean
    Dim port As String
    Dim fileNum As Integer

    outError = ""
    port = ZplPrinterPort()
    If Len(port) = 0 Then
        outError = "No ZplPrinterPort is configured. Set it in the " & _
            CONFIG_SHEET_NAME & " sheet, for example \\printserver\zebra1 " & _
            "or LPT1."
        Exit Function
    End If

    On Error GoTo Failed
    fileNum = FreeFile
    Open port For Output As #fileNum
    Print #fileNum, zpl;
    Close #fileNum

    SendZplToPort = True
    Exit Function

Failed:
    outError = "Could not write to """ & port & """: " & Err.Description & _
        ". Check that the printer share exists and accepts raw data."
    On Error Resume Next
    If fileNum <> 0 Then Close #fileNum
    On Error GoTo 0
End Function

' Saves ZPL to a file, for sites that send jobs with their own spooling tool or
' need to inspect the output while validating a printer.
'
' The file contains specimen identifiers in clear text. Write it inside the
' protected directory used for label work and delete it once sent; do not leave
' it in a user's Downloads or Desktop folder.
Public Function SaveZplToFile(ByVal zpl As String, ByVal path As String, _
                              ByRef outError As String) As Boolean
    Dim fileNum As Integer

    outError = ""
    On Error GoTo Failed
    fileNum = FreeFile
    Open path For Output As #fileNum
    Print #fileNum, zpl;
    Close #fileNum
    SaveZplToFile = True
    Exit Function

Failed:
    outError = "Could not write """ & path & """: " & Err.Description
    On Error Resume Next
    If fileNum <> 0 Then Close #fileNum
    On Error GoTo 0
End Function
