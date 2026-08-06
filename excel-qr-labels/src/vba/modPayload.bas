Attribute VB_Name = "modPayload"
'==============================================================
' modPayload
'
' Builds and validates the text that goes into a specimen label's QR symbol.
'
' THIS MODULE IS THE PRIMARY HIPAA CONTROL IN THIS ADD-IN.
'
' The rule it enforces is data minimisation (45 CFR 164.502(b), "minimum
' necessary"): a label on a tube is readable by anyone who handles or sees that
' tube -- couriers, freezer technicians, visitors, anyone with a phone camera --
' and it survives for as long as the specimen does. So the label carries an
' internal accession identifier and nothing else. Name, date of birth, medical
' record number, ordering provider and diagnosis stay in the access-controlled
' worksheet and are never encoded, never printed.
'
' A QR symbol is not a privacy measure. It is a machine-readable rendering of
' plain text that any phone will decode instantly. Encoding PHI in a QR code is
' exactly as much of a disclosure as printing it in words.
'
' ScreenPayloadForPhi below is a safety net, not a substitute for building the
' payload correctly. It looks for the shapes of common identifiers and refuses
' obvious mistakes, but it cannot recognise a name it has never seen. Keep the
' payload template restricted to identifier columns.
'
' Depends on: modConfig
'==============================================================
Option Explicit

' Characters permitted in a payload. Restricted to QR alphanumeric mode's
' charset minus the shell- and CSV-hostile ones, which keeps symbols small
' (alphanumeric mode packs 2 characters per 11 bits versus 1 per 8 in byte mode)
' and keeps identifiers safe to paste into a LIMS.
Private Const PAYLOAD_ALLOWED As String = _
    "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ-."

' Characters that are payload formatting rather than identifier content.
Public Const PAYLOAD_SEPARATORS As String = "-."

' Longest payload we will put on a label. A 20-character alphanumeric payload
' fits QR version 1 at ECC level Q, keeping the symbol at 21x21 modules so its
' modules stay large enough to scan at cryo-label size. See
' docs/LABEL-GEOMETRY.md for the arithmetic.
Public Const PAYLOAD_MAX_LENGTH As Long = 20

Public Type TPayloadResult
    Payload As String            ' text to encode, empty if not ok
    Ok As Boolean
    Message As String            ' operator-facing reason when Ok is False
End Type

'--------------------------------------------------------------
' Payload construction
'--------------------------------------------------------------

' Builds a label payload from a case number and an optional aliquot suffix.
'
' The payload format is deliberately boring:
'
'     <caseNumber>[-<aliquot>][<checkChar>]
'
' for example  26-0001-D1K  =  case 26-0001, DNA aliquot 1, check character K.
'
' The check character is appended when modConfig.AppendCheckCharacter is True.
' It turns a single mistyped or misread character into a rejected scan instead
' of a silent mix-up between two real specimens, which is the failure mode that
' actually harms patients in a molecular lab.
Public Function BuildPayload(ByVal caseNumber As String, _
                             Optional ByVal aliquot As String = "") As TPayloadResult
    Dim result As TPayloadResult
    Dim raw As String

    caseNumber = NormaliseIdentifier(caseNumber)
    aliquot = NormaliseIdentifier(aliquot)

    If Len(caseNumber) = 0 Then
        result.Ok = False
        result.Message = "Case number is empty. Every label needs a case number."
        BuildPayload = result
        Exit Function
    End If

    raw = caseNumber
    If Len(aliquot) > 0 Then raw = raw & "-" & aliquot

    result = ValidatePayload(raw)
    If Not result.Ok Then
        BuildPayload = result
        Exit Function
    End If

    If AppendCheckCharacter() Then
        raw = raw & CheckCharacter(raw)
        ' Re-validate: the check character must not push us over the limit.
        result = ValidatePayload(raw)
        If Not result.Ok Then
            BuildPayload = result
            Exit Function
        End If
    End If

    result.Payload = raw
    result.Ok = True
    result.Message = ""
    BuildPayload = result
End Function

' Uppercases, trims, and collapses common separators to "-". Does not strip
' disallowed characters -- ValidatePayload reports those so the operator sees
' precisely what was wrong rather than a silently mangled identifier.
Public Function NormaliseIdentifier(ByVal value As String) As String
    Dim s As String
    s = Trim$(CStr(value))
    s = UCase$(s)
    s = Replace(s, " ", "-")
    s = Replace(s, "_", "-")
    s = Replace(s, "/", "-")
    ' Collapse runs of separators.
    Do While InStr(s, "--") > 0
        s = Replace(s, "--", "-")
    Loop
    ' Trim leading and trailing separators.
    Do While Len(s) > 0 And Left$(s, 1) = "-"
        s = Mid$(s, 2)
    Loop
    Do While Len(s) > 0 And Right$(s, 1) = "-"
        s = Left$(s, Len(s) - 1)
    Loop
    NormaliseIdentifier = s
End Function

' Checks a payload against the character allow-list, the length cap and the PHI
' screen. Returns Ok = False with an operator-facing message on any failure.
Public Function ValidatePayload(ByVal payload As String) As TPayloadResult
    Dim result As TPayloadResult
    Dim i As Long, ch As String, bad As String
    Dim phiReason As String

    result.Payload = payload

    If Len(payload) = 0 Then
        result.Ok = False
        result.Message = "Payload is empty."
        ValidatePayload = result
        Exit Function
    End If

    If Len(payload) > PAYLOAD_MAX_LENGTH Then
        result.Ok = False
        result.Message = "Payload """ & payload & """ is " & Len(payload) & _
            " characters; the limit is " & PAYLOAD_MAX_LENGTH & _
            ". A longer payload needs a larger QR symbol than a cryo label " & _
            "can carry legibly. Shorten the case number or aliquot code."
        ValidatePayload = result
        Exit Function
    End If

    For i = 1 To Len(payload)
        ch = Mid$(payload, i, 1)
        If InStr(1, PAYLOAD_ALLOWED, ch, vbBinaryCompare) = 0 Then
            If InStr(1, bad, ch, vbBinaryCompare) = 0 Then bad = bad & ch
        End If
    Next i
    If Len(bad) > 0 Then
        result.Ok = False
        result.Message = "Payload """ & payload & """ contains characters that " & _
            "are not allowed on a label: " & bad & ". Permitted characters are " & _
            "A-Z, 0-9, hyphen and full stop."
        ValidatePayload = result
        Exit Function
    End If

    phiReason = ScreenPayloadForPhi(payload)
    If Len(phiReason) > 0 Then
        result.Ok = False
        result.Message = "Refusing to encode """ & payload & """: " & phiReason & _
            " Labels must carry an internal identifier only -- see " & _
            "docs/HIPAA-COMPLIANCE.md."
        ValidatePayload = result
        Exit Function
    End If

    result.Ok = True
    ValidatePayload = result
End Function

'--------------------------------------------------------------
' PHI screen
'--------------------------------------------------------------

' Looks for the shapes of identifiers that must never reach a label. Returns an
' empty string when the payload looks like an internal identifier, otherwise a
' sentence explaining what was recognised.
'
' This is a backstop against a mis-mapped column, not a classifier. It cannot
' recognise a surname, so it does not try; the real control is that the payload
' template only ever references identifier columns.
'
' The numeric-shape rules (SSN, telephone, date) apply only to payloads that
' contain no letters. That restriction is deliberate and load-bearing: an
' accession number such as 26-0001-D125 carries nine digits, and a screen that
' refused it would block ordinary work at the bench. Staff would then get the
' screen switched off, which loses the safeguard altogether -- so a false
' positive here is not a minor annoyance, it is how the control dies. Every
' identifier this add-in generates carries either an alphabetic aliquot code or
' an alphanumeric check character, whereas a bare run of digits is exactly what
' a pasted Social Security number, telephone number or date of birth looks like.
'
' The token rules (MRN, DOB, NAME, ...) always apply; those are unambiguous.
Public Function ScreenPayloadForPhi(ByVal payload As String) As String
    Dim s As String
    Dim digits As String, i As Long, ch As String
    Dim hasLetters As Boolean

    s = UCase$(payload)

    For i = 1 To Len(s)
        ch = Mid$(s, i, 1)
        If ch >= "0" And ch <= "9" Then
            digits = digits & ch
        ElseIf ch >= "A" And ch <= "Z" Then
            hasLetters = True
        End If
    Next i

    ' An explicit label naming a direct identifier.
    If ContainsAnyToken(s, "MRN,SSN,DOB,NAME,PATIENT,BIRTH,PHONE,ADDRESS," & _
                           "EMAIL,INSURANCE,MEDICARE,MEDICAID") Then
        ScreenPayloadForPhi = "it names a direct patient identifier."
        Exit Function
    End If

    If Not hasLetters Then
        ' A US Social Security number: nine bare digits, or hyphenated 3-2-4.
        If Len(digits) = 9 And digits = s Then
            ScreenPayloadForPhi = "it is nine digits, the shape of a Social " & _
                "Security number."
            Exit Function
        End If
        If LooksLikeSsnPattern(s) Then
            ScreenPayloadForPhi = "it matches the 3-2-4 digit grouping of a " & _
                "Social Security number."
            Exit Function
        End If

        ' A date of birth in any of the usual renderings.
        If LooksLikeDate(s) Then
            ScreenPayloadForPhi = "it looks like a calendar date, which on a " & _
                "specimen label usually means a date of birth."
            Exit Function
        End If

        ' A telephone number: ten bare digits with a plausible area code.
        If Len(digits) = 10 And digits = s And Left$(digits, 1) >= "2" Then
            ScreenPayloadForPhi = "it is ten digits, the shape of a " & _
                "telephone number."
            Exit Function
        End If
    End If

    ScreenPayloadForPhi = ""
End Function

Private Function LooksLikeSsnPattern(ByVal s As String) As Boolean
    Dim parts() As String
    parts = Split(s, "-")
    If UBound(parts) - LBound(parts) + 1 <> 3 Then Exit Function
    LooksLikeSsnPattern = AllDigits(parts(0)) And Len(parts(0)) = 3 _
                          And AllDigits(parts(1)) And Len(parts(1)) = 2 _
                          And AllDigits(parts(2)) And Len(parts(2)) = 4
End Function

' Recognises 8-digit dates and separated dates such as 1980-01-31, 01-31-1980
' and 31.01.1980. Deliberately conservative: a two-part value like 26-0001 is
' an accession number, not a date, and must not be flagged.
Private Function LooksLikeDate(ByVal s As String) As Boolean
    Dim parts() As String
    Dim a As String, b As String, c As String
    Dim sep As String, i As Long
    Dim seps As Variant

    ' Bare 8 digits that parse as a plausible calendar date, e.g. 19800131.
    If Len(s) = 8 And AllDigits(s) Then
        If IsPlausibleYear(CLng(Left$(s, 4))) _
           And IsMonth(CLng(Mid$(s, 5, 2))) And IsDay(CLng(Right$(s, 2))) Then
            LooksLikeDate = True
            Exit Function
        End If
        If IsMonth(CLng(Left$(s, 2))) And IsDay(CLng(Mid$(s, 3, 2))) _
           And IsPlausibleYear(CLng(Right$(s, 4))) Then
            LooksLikeDate = True
            Exit Function
        End If
    End If

    seps = Array("-", ".")
    For i = LBound(seps) To UBound(seps)
        sep = CStr(seps(i))
        parts = Split(s, sep)
        If UBound(parts) - LBound(parts) + 1 = 3 Then
            a = parts(0): b = parts(1): c = parts(2)
            If AllDigits(a) And AllDigits(b) And AllDigits(c) Then
                ' year-month-day
                If Len(a) = 4 Then
                    If IsPlausibleYear(CLng(a)) And IsMonth(CLng(b)) _
                       And IsDay(CLng(c)) Then
                        LooksLikeDate = True
                        Exit Function
                    End If
                End If
                ' month-day-year and day-month-year
                If Len(c) = 4 Then
                    If IsPlausibleYear(CLng(c)) Then
                        If (IsMonth(CLng(a)) And IsDay(CLng(b))) _
                           Or (IsDay(CLng(a)) And IsMonth(CLng(b))) Then
                            LooksLikeDate = True
                            Exit Function
                        End If
                    End If
                End If
            End If
        End If
    Next i
End Function

Private Function IsPlausibleYear(ByVal y As Long) As Boolean
    IsPlausibleYear = (y >= 1900 And y <= Year(Now()))
End Function

Private Function IsMonth(ByVal m As Long) As Boolean
    IsMonth = (m >= 1 And m <= 12)
End Function

Private Function IsDay(ByVal d As Long) As Boolean
    IsDay = (d >= 1 And d <= 31)
End Function

Private Function AllDigits(ByVal s As String) As Boolean
    Dim i As Long, ch As String
    If Len(s) = 0 Then Exit Function
    For i = 1 To Len(s)
        ch = Mid$(s, i, 1)
        If ch < "0" Or ch > "9" Then Exit Function
    Next i
    AllDigits = True
End Function

' True if s contains any of the comma-separated tokens as a whole word, where
' word boundaries are the payload separators.
Private Function ContainsAnyToken(ByVal s As String, _
                                  ByVal tokenList As String) As Boolean
    Dim tokens() As String, i As Long
    Dim padded As String

    padded = "-" & Replace(s, ".", "-") & "-"
    tokens = Split(tokenList, ",")
    For i = LBound(tokens) To UBound(tokens)
        If InStr(1, padded, "-" & tokens(i) & "-", vbBinaryCompare) > 0 Then
            ContainsAnyToken = True
            Exit Function
        End If
    Next i
End Function

'--------------------------------------------------------------
' Check character
'--------------------------------------------------------------

' Computes a single check character over a payload using the ISO/IEC 7064 MOD
' 37,36 algorithm, whose alphabet is the digits 0-9 and the letters A-Z.
'
' MOD 37,36 detects every single-character substitution and every transposition
' of two adjacent characters -- the two errors a human reading or keying an
' accession number actually makes. A parity digit or simple sum does not.
' tests/test_payload_reference.py proves both properties exhaustively against
' the reference implementation this mirrors.
'
' Separator characters ("-" and ".") are excluded from the computation, so their
' placement is not protected; the payload template fixes it instead.
Public Function CheckCharacter(ByVal payload As String) As String
    Const ALPHABET As String = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    Dim i As Long, ch As String, value As Long
    Dim p As Long, s As Long

    p = 36
    For i = 1 To Len(payload)
        ch = Mid$(payload, i, 1)
        If InStr(1, PAYLOAD_SEPARATORS, ch, vbBinaryCompare) = 0 Then
            value = InStr(1, ALPHABET, ch, vbBinaryCompare) - 1
            If value < 0 Then
                Err.Raise vbObjectError + 1101, "modPayload.CheckCharacter", _
                    "Character """ & ch & """ is not in the check-character " & _
                    "alphabet. Validate the payload before computing a check " & _
                    "character."
            End If
            s = (p + value) Mod 36
            If s = 0 Then s = 36
            p = (2 * s) Mod 37
        End If
    Next i

    CheckCharacter = Mid$(ALPHABET, ((37 - p) Mod 36) + 1, 1)
End Function

' Verifies a payload whose last character is a MOD 37,36 check character.
Public Function VerifyCheckCharacter(ByVal payloadWithCheck As String) As Boolean
    Dim body As String, lastCh As String

    If Len(payloadWithCheck) < 2 Then Exit Function
    lastCh = Right$(payloadWithCheck, 1)
    If InStr(1, PAYLOAD_SEPARATORS, lastCh, vbBinaryCompare) > 0 Then Exit Function

    body = Left$(payloadWithCheck, Len(payloadWithCheck) - 1)
    On Error GoTo NotValid
    VerifyCheckCharacter = (lastCh = CheckCharacter(body))
    Exit Function

NotValid:
    VerifyCheckCharacter = False
End Function
