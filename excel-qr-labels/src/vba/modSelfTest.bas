Attribute VB_Name = "modSelfTest"
'==============================================================
' modSelfTest
'
' Verifies the encoder and the payload rules inside Excel, on the machine that
' will print the labels, against vectors frozen from the validated reference
' implementation.
'
' WHY THIS EXISTS AND WHY IT GATES PRINTING
'   The Python suite in tests/ proves the reference encoder is correct, but it
'   runs on a developer's machine, not on the bench workstation. Between the two
'   sit a hand port to VBA, a module import step, whatever Excel version the site
'   has, and the possibility that someone edited a module. Any of those can break
'   the encoder in a way that still produces a plausible-looking square of black
'   and white -- which is the dangerous failure, because it prints, it looks
'   fine, and it scans as the wrong specimen or not at all.
'
'   So label generation refuses to run until this has passed in the current
'   Excel session (modConfig.RequireSelfTest, on by default). The check costs
'   about a second and is the difference between "the encoder is probably fine"
'   and "the encoder produced exactly the expected modules for 23 symbols
'   covering every version, error-correction level, mask and encoding mode we
'   support".
'
' A FAILURE IS NOT A WARNING
'   If this reports a failure, stop. Do not print labels, do not relabel tubes,
'   and follow docs/VALIDATION.md. A failing encoder is a mislabelling hazard.
'
' Depends on: modQREncode, modQRVectors, modPayload, modAudit, modConfig
'==============================================================
Option Explicit

Private mPassed As Boolean
Private mLastReport As String
Private mLastRunAt As Date

'--------------------------------------------------------------
' Public API
'--------------------------------------------------------------

' True when the self-test has passed in this Excel session.
'
' Deliberately session-scoped: reopening Excel re-imports and re-JITs the
' project, so a pass from yesterday says nothing about today's state.
Public Function SelfTestHasPassed() As Boolean
    SelfTestHasPassed = mPassed
End Function

Public Function SelfTestReport() As String
    If Len(mLastReport) = 0 Then
        SelfTestReport = "The self-test has not been run in this session."
    Else
        SelfTestReport = mLastReport
    End If
End Function

' Runs every self-test and reports the result to the operator.
Public Sub RunAllSelfTests()
    Dim passed As Boolean
    passed = RunSelfTestsQuiet()

    If passed Then
        MsgBox SelfTestReport(), vbInformation, "QR label self-test: PASSED"
    Else
        MsgBox SelfTestReport() & vbNewLine & vbNewLine & _
               "DO NOT PRINT LABELS." & vbNewLine & _
               "A failing encoder can produce symbols that scan as the wrong " & _
               "specimen. Follow docs/VALIDATION.md before using this add-in.", _
               vbCritical, "QR label self-test: FAILED"
    End If
End Sub

' Runs the tests without showing a dialog. Returns True on success.
Public Function RunSelfTestsQuiet() As Boolean
    Dim failures As String, failureCount As Long
    Dim report As String
    Dim detail As String
    Dim encoderChecked As Long, checkChecked As Long
    Dim startTime As Double

    startTime = Timer

    mPassed = False
    mLastReport = ""
    mLastRunAt = Now()

    detail = TestEncoderVectors(encoderChecked)
    If Len(detail) > 0 Then
        failureCount = failureCount + 1
        failures = failures & vbNewLine & "- encoder vectors: " & detail
    End If

    detail = TestCheckCharacterVectors(checkChecked)
    If Len(detail) > 0 Then
        failureCount = failureCount + 1
        failures = failures & vbNewLine & "- check character: " & detail
    End If

    detail = TestCheckCharacterDetectsErrors()
    If Len(detail) > 0 Then
        failureCount = failureCount + 1
        failures = failures & vbNewLine & "- check character error detection: " & detail
    End If

    detail = TestPhiScreen()
    If Len(detail) > 0 Then
        failureCount = failureCount + 1
        failures = failures & vbNewLine & "- PHI screen: " & detail
    End If

    detail = TestPayloadLimits()
    If Len(detail) > 0 Then
        failureCount = failureCount + 1
        failures = failures & vbNewLine & "- payload limits: " & detail
    End If

    If failureCount = 0 Then
        mPassed = True
        report = "All self-tests passed in " & _
                 Format$(Timer - startTime, "0.0") & " s." & vbNewLine & _
                 vbNewLine & _
                 "Encoder: " & encoderChecked & " symbol(s) matched the " & _
                 "expected modules exactly, covering QR versions 1-10, all " & _
                 "four error-correction levels, all eight mask patterns and " & _
                 "numeric, alphanumeric and byte encoding modes." & vbNewLine & _
                 "Check character: " & checkChecked & " vector(s) matched, " & _
                 "and every single-character substitution and adjacent " & _
                 "transposition was detected." & vbNewLine & _
                 "PHI screen and payload limits: behaving as specified." & _
                 vbNewLine & vbNewLine & _
                 "Run at " & Format$(mLastRunAt, "yyyy-mm-dd hh:nn:ss") & _
                 " by " & OperatorId() & " on " & MachineName() & "."
    Else
        report = failureCount & " self-test group(s) FAILED:" & failures
    End If

    mLastReport = report

    ' Record the outcome. A self-test result is exactly the kind of event an
    ' audit needs: it establishes whether the system was known-good at the time
    ' a batch of labels was printed.
    If mPassed Then
        LogEvent "SELFTEST_PASS", "", 0, _
                 encoderChecked & " symbols, " & checkChecked & " check vectors"
    Else
        LogEvent "SELFTEST_FAIL", "", 0, Replace(report, vbNewLine, " | ")
    End If

    RunSelfTestsQuiet = mPassed
End Function

'--------------------------------------------------------------
' Encoder
'--------------------------------------------------------------

' Encodes every frozen vector and compares the result module by module.
' Returns "" on success, otherwise a description of the first failure.
Private Function TestEncoderVectors(ByRef outChecked As Long) As String
    Dim i As Long, r As Long, c As Long
    Dim payload As String
    Dim ecl As Long, expectedMask As Long, expectedVersion As Long
    Dim autoMask As Boolean
    Dim expectedRows() As String
    Dim matrix() As Byte
    Dim version As Long, mask As Long
    Dim n As Long
    Dim forceMask As Long
    Dim expectedRow As String

    outChecked = 0

    For i = 1 To VECTOR_COUNT
        GetVector i, payload, ecl, expectedMask, expectedVersion, autoMask
        expectedRows = GetVectorRows(i)

        ' Vectors flagged autoMask exercise the mask-penalty scoring as well, so
        ' those are encoded with automatic selection and the chosen mask checked.
        If autoMask Then
            forceMask = -1
        Else
            forceMask = expectedMask
        End If

        On Error GoTo EncodeError
        matrix = QREncode(payload, ecl, version, mask, forceMask)
        On Error GoTo 0

        If version <> expectedVersion Then
            TestEncoderVectors = "vector " & i & " (" & VectorLabel(payload) & _
                ") produced version " & version & ", expected " & expectedVersion
            Exit Function
        End If

        If mask <> expectedMask Then
            TestEncoderVectors = "vector " & i & " (" & VectorLabel(payload) & _
                ") selected mask " & mask & ", expected " & expectedMask & _
                IIf(autoMask, " (automatic selection: the mask-penalty " & _
                    "scoring is wrong)", "")
            Exit Function
        End If

        n = QRModuleCount(version)
        If UBound(expectedRows) - LBound(expectedRows) + 1 <> n Then
            TestEncoderVectors = "vector " & i & " has " & _
                (UBound(expectedRows) - LBound(expectedRows) + 1) & _
                " expected rows for a " & n & "-module symbol; the vector " & _
                "module is inconsistent with the encoder"
            Exit Function
        End If

        For r = 0 To n - 1
            expectedRow = expectedRows(r)
            If Len(expectedRow) <> n Then
                TestEncoderVectors = "vector " & i & " row " & r & " has " & _
                    Len(expectedRow) & " modules, expected " & n
                Exit Function
            End If
            For c = 0 To n - 1
                If CStr(matrix(r, c)) <> Mid$(expectedRow, c + 1, 1) Then
                    TestEncoderVectors = "vector " & i & " (" & _
                        VectorLabel(payload) & ", v" & version & " ECC" & _
                        QREclName(ecl) & " mask " & mask & ") differs at row " & _
                        r & ", column " & c & ": got " & matrix(r, c) & _
                        ", expected " & Mid$(expectedRow, c + 1, 1)
                    Exit Function
                End If
            Next c
        Next r

        outChecked = outChecked + 1
    Next i

    Exit Function

EncodeError:
    TestEncoderVectors = "vector " & i & " (" & VectorLabel(payload) & _
        ") raised an error: " & Err.Description
End Function

Private Function VectorLabel(ByVal payload As String) As String
    If Len(payload) > 16 Then
        VectorLabel = Left$(payload, 13) & "..."
    Else
        VectorLabel = payload
    End If
End Function

'--------------------------------------------------------------
' Check character
'--------------------------------------------------------------

Private Function TestCheckCharacterVectors(ByRef outChecked As Long) As String
    Dim i As Long
    Dim body As String, expected As String, actual As String

    outChecked = 0

    For i = 1 To CHECK_VECTOR_COUNT
        GetCheckVector i, body, expected

        On Error GoTo CheckError
        actual = CheckCharacter(body)
        On Error GoTo 0

        If actual <> expected Then
            TestCheckCharacterVectors = "CheckCharacter(""" & body & """) " & _
                "returned """ & actual & """, expected """ & expected & _
                """. The VBA implementation disagrees with ISO/IEC 7064 " & _
                "MOD 37,36, so identifiers validated elsewhere will be rejected."
            Exit Function
        End If

        If Not VerifyCheckCharacter(body & expected) Then
            TestCheckCharacterVectors = "VerifyCheckCharacter rejected the " & _
                "correctly checked payload """ & body & expected & """."
            Exit Function
        End If

        outChecked = outChecked + 1
    Next i

    Exit Function

CheckError:
    TestCheckCharacterVectors = "CheckCharacter(""" & body & """) raised: " & _
        Err.Description
End Function

' Confirms the two error classes MOD 37,36 is chosen for are actually detected.
' A check character that fails to catch these is worse than none, because staff
' will trust it.
Private Function TestCheckCharacterDetectsErrors() As String
    Const ALPHABET As String = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    Dim body As String, checked As String
    Dim pos As Long, k As Long
    Dim original As String, replacement As String
    Dim corrupted As String
    Dim a As String, b As String

    body = "26-0001-D1"
    checked = body & CheckCharacter(body)

    ' Every single-character substitution must be rejected.
    For pos = 1 To Len(checked)
        original = Mid$(checked, pos, 1)
        If InStr(1, PAYLOAD_SEPARATORS, original, vbBinaryCompare) = 0 Then
            For k = 1 To Len(ALPHABET)
                replacement = Mid$(ALPHABET, k, 1)
                If replacement <> original Then
                    corrupted = checked
                    Mid$(corrupted, pos, 1) = replacement
                    If VerifyCheckCharacter(corrupted) Then
                        TestCheckCharacterDetectsErrors = _
                            "substitution at position " & pos & " (" & _
                            original & " -> " & replacement & ") in """ & _
                            checked & """ was NOT detected"
                        Exit Function
                    End If
                End If
            Next k
        End If
    Next pos

    ' Every transposition of two adjacent characters must be rejected.
    For pos = 1 To Len(checked) - 1
        a = Mid$(checked, pos, 1)
        b = Mid$(checked, pos + 1, 1)
        If a <> b _
           And InStr(1, PAYLOAD_SEPARATORS, a, vbBinaryCompare) = 0 _
           And InStr(1, PAYLOAD_SEPARATORS, b, vbBinaryCompare) = 0 Then
            corrupted = checked
            Mid$(corrupted, pos, 1) = b
            Mid$(corrupted, pos + 1, 1) = a
            If VerifyCheckCharacter(corrupted) Then
                TestCheckCharacterDetectsErrors = "transposition of " & a & _
                    " and " & b & " at position " & pos & " in """ & checked & _
                    """ was NOT detected"
                Exit Function
            End If
        End If
    Next pos
End Function

'--------------------------------------------------------------
' Payload rules
'--------------------------------------------------------------

' The PHI screen has to fire on direct identifiers AND stay quiet on ordinary
' accession numbers. The false-positive half matters just as much: a screen that
' blocks routine work gets switched off, and then it protects nothing.
Private Function TestPhiScreen() As String
    Dim mustFire As Variant, mustPass As Variant
    Dim i As Long

    mustFire = Array("123456789", "123-45-6789", "1980-01-31", "01-31-1980", _
                     "19800131", "MRN-4471", "DOB-1980", "PATIENT-12", _
                     "NAME-SMITH", "4155550142")
    mustPass = Array("26-0001", "26-0001-D1", "26-0001-R1", "C260806001", _
                     "MAS26000142K", "26-0001-D125", "P26-0042-D03", "A1", _
                     "0001", "24-9999-R12")

    For i = LBound(mustFire) To UBound(mustFire)
        If Len(ScreenPayloadForPhi(CStr(mustFire(i)))) = 0 Then
            TestPhiScreen = """" & mustFire(i) & """ should have been " & _
                "refused as a direct identifier but was accepted"
            Exit Function
        End If
    Next i

    For i = LBound(mustPass) To UBound(mustPass)
        If Len(ScreenPayloadForPhi(CStr(mustPass(i)))) > 0 Then
            TestPhiScreen = """" & mustPass(i) & """ is a normal accession " & _
                "number but was refused: " & ScreenPayloadForPhi(CStr(mustPass(i))) & _
                " A screen that blocks routine work will be disabled, so this " & _
                "is a failure, not a warning."
            Exit Function
        End If
    Next i
End Function

Private Function TestPayloadLimits() As String
    Dim result As TPayloadResult
    Dim longBody As String

    ' Disallowed characters must be refused.
    result = ValidatePayload("26*0001")
    If result.Ok Then
        TestPayloadLimits = "a payload containing ""*"" was accepted"
        Exit Function
    End If

    ' Over-length payloads must be refused.
    longBody = String$(PAYLOAD_MAX_LENGTH + 1, "A")
    result = ValidatePayload(longBody)
    If result.Ok Then
        TestPayloadLimits = "a payload of " & Len(longBody) & _
            " characters was accepted; the limit is " & PAYLOAD_MAX_LENGTH
        Exit Function
    End If

    ' Empty payloads must be refused.
    result = ValidatePayload("")
    If result.Ok Then
        TestPayloadLimits = "an empty payload was accepted"
        Exit Function
    End If

    ' A normal identifier must round-trip through BuildPayload.
    result = BuildPayload("26-0001", "D1")
    If Not result.Ok Then
        TestPayloadLimits = "BuildPayload rejected the ordinary identifier " & _
            "26-0001 / D1: " & result.Message
        Exit Function
    End If
    If AppendCheckCharacter() Then
        If Not VerifyCheckCharacter(result.Payload) Then
            TestPayloadLimits = "BuildPayload produced """ & result.Payload & _
                """, whose check character does not verify"
            Exit Function
        End If
    End If

    ' A payload at the cap must still fit a symbol a cryo label can carry.
    On Error GoTo VersionError
    If QRRequiredVersion(String$(PAYLOAD_MAX_LENGTH, "A"), ECL_Q) > 2 Then
        TestPayloadLimits = "a payload of " & PAYLOAD_MAX_LENGTH & _
            " characters needs QR version " & _
            QRRequiredVersion(String$(PAYLOAD_MAX_LENGTH, "A"), ECL_Q) & _
            " at ECC Q, which is too large to print legibly on a cryo label"
        Exit Function
    End If
    On Error GoTo 0
    Exit Function

VersionError:
    TestPayloadLimits = "could not size a maximum-length payload: " & _
        Err.Description
End Function
