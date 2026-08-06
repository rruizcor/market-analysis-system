<#
.SYNOPSIS
    Builds QRSpecimenLabels.xlam from the VBA sources in src/vba.

.DESCRIPTION
    Creates a new workbook, imports every .bas module, saves it as an Excel
    add-in, then injects the ribbon definition into the resulting package.

    The .xlam is a build artefact and is deliberately NOT committed to the
    repository: a binary Office file cannot be reviewed in a diff, so a change
    to the code inside it would be invisible. Building from source means the
    modules that reach a lab machine are the modules that were reviewed.

    Requires:
      * Windows with Excel installed (the VBA project object model is only
        reachable through Excel itself).
      * "Trust access to the VBA project object model" enabled in
        Excel > File > Options > Trust Center > Trust Center Settings >
        Macro Settings. This is a developer-machine setting. Do NOT enable it
        on bench workstations -- it lets any macro rewrite any macro.

    If scripting Excel is not permitted on your build machine, import the
    modules by hand instead; see docs/DEPLOYMENT.md, "Manual build".

.PARAMETER OutputPath
    Where to write the .xlam. Defaults to build/QRSpecimenLabels.xlam.

.PARAMETER SkipRibbon
    Build without the custom ribbon tab. The macros remain callable from the
    Macro dialog. Use this only to isolate a ribbon problem.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File tools\Build-Addin.ps1

.EXAMPLE
    powershell -File tools\Build-Addin.ps1 -OutputPath C:\temp\labels.xlam
#>
[CmdletBinding()]
param(
    [string]$OutputPath,
    [switch]$SkipRibbon
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

# Excel constants. Declared explicitly because the interop enums are not
# available when Excel is driven late-bound.
$xlOpenXMLAddIn = 55

$repoRoot = Split-Path -Parent $PSScriptRoot
$vbaDir   = Join-Path $repoRoot 'src\vba'
$ribbonXml = Join-Path $repoRoot 'src\ribbon\customUI14.xml'

if (-not $OutputPath) {
    $OutputPath = Join-Path $repoRoot 'build\QRSpecimenLabels.xlam'
}

$buildDir = Split-Path -Parent $OutputPath
if (-not (Test-Path $buildDir)) {
    New-Item -ItemType Directory -Path $buildDir -Force | Out-Null
}

# Import order matters only for readability -- VBA resolves across modules
# regardless -- but generated modules are listed first so a missing generated
# file fails the build early and obviously.
$moduleOrder = @(
    'modQRTables.bas',
    'modQRVectors.bas',
    'modQREncode.bas',
    'modConfig.bas',
    'modAudit.bas',
    'modPayload.bas',
    'modQRRender.bas',
    'modLabelSheet.bas',
    'modZPL.bas',
    'modSelfTest.bas',
    'modUI.bas'
)

Write-Host 'Building QRSpecimenLabels.xlam' -ForegroundColor Cyan
Write-Host "  source : $vbaDir"
Write-Host "  output : $OutputPath"
Write-Host ''

# --- Verify every module is present before starting Excel -------------------

$missing = @()
foreach ($name in $moduleOrder) {
    if (-not (Test-Path (Join-Path $vbaDir $name))) { $missing += $name }
}
if ($missing.Count -gt 0) {
    throw ("Missing module(s): {0}. Generated modules are produced by " +
           "'python tools/make_vba_tables.py' and " +
           "'python tools/make_vba_vectors.py'." -f ($missing -join ', '))
}

$onDisk = Get-ChildItem -Path $vbaDir -Filter '*.bas' | Select-Object -ExpandProperty Name
$unlisted = $onDisk | Where-Object { $moduleOrder -notcontains $_ }
if ($unlisted) {
    throw ("These modules exist in src/vba but are not in this script's " +
           "import list, so they would be silently left out of the add-in: " +
           ($unlisted -join ', '))
}

# --- Build -----------------------------------------------------------------

$excel = $null
$book = $null
try {
    Write-Host 'Starting Excel...'
    $excel = New-Object -ComObject Excel.Application
    $excel.Visible = $false
    $excel.DisplayAlerts = $false

    $book = $excel.Workbooks.Add()

    # Fail with a clear explanation rather than a COM error, because this is by
    # far the most common reason the build stops.
    try {
        $null = $book.VBProject.VBComponents.Count
    } catch {
        throw ("Cannot reach the VBA project. Enable Excel > File > Options > " +
               "Trust Center > Trust Center Settings > Macro Settings > " +
               "'Trust access to the VBA project object model' on this build " +
               "machine, then run this script again. Do not enable it on " +
               "bench workstations.")
    }

    foreach ($name in $moduleOrder) {
        $path = Join-Path $vbaDir $name
        Write-Host "  importing $name"
        $null = $book.VBProject.VBComponents.Import($path)
    }

    $book.VBProject.Name = 'QRSpecimenLabels'

    # Remove the default worksheets Excel created; the add-in supplies its own
    # settings sheet on first use. An add-in must keep at least one sheet.
    while ($book.Worksheets.Count -gt 1) {
        $book.Worksheets.Item($book.Worksheets.Count).Delete()
    }
    $book.Worksheets.Item(1).Name = 'About'
    $book.Worksheets.Item(1).Range('A1').Value2 = 'QR Specimen Labels'
    $book.Worksheets.Item(1).Range('A2').Value2 =
        'Built from source. See docs/ in the excel-qr-labels repository.'
    $book.Worksheets.Item(1).Range('A3').Value2 =
        ('Built {0} from {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $vbaDir)

    if (Test-Path $OutputPath) { Remove-Item $OutputPath -Force }

    Write-Host 'Saving add-in...'
    $book.SaveAs($OutputPath, $xlOpenXMLAddIn)
    $book.Close($false)
    $book = $null
}
finally {
    if ($book) { try { $book.Close($false) } catch { } }
    if ($excel) {
        try { $excel.Quit() } catch { }
        [void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($excel)
    }
    [GC]::Collect()
    [GC]::WaitForPendingFinalizers()
}

# --- Inject the ribbon -----------------------------------------------------

if (-not $SkipRibbon) {
    if (-not (Test-Path $ribbonXml)) {
        throw "Ribbon definition not found at $ribbonXml"
    }

    Write-Host 'Injecting ribbon...'
    Add-Type -AssemblyName System.IO.Compression.FileSystem | Out-Null

    $zip = [System.IO.Compression.ZipFile]::Open($OutputPath, 'Update')
    try {
        # Replace any existing entry so a rebuild does not stack duplicates.
        $existing = $zip.Entries | Where-Object { $_.FullName -eq 'customUI/customUI14.xml' }
        if ($existing) { $existing.Delete() }

        $entry = $zip.CreateEntry('customUI/customUI14.xml')
        $writer = New-Object System.IO.StreamWriter($entry.Open())
        try { $writer.Write([System.IO.File]::ReadAllText($ribbonXml)) }
        finally { $writer.Dispose() }

        # The package needs a relationship from the document to the ribbon part,
        # or Office ignores customUI14.xml without any error message.
        $relsEntry = $zip.Entries | Where-Object { $_.FullName -eq '_rels/.rels' }
        if (-not $relsEntry) { throw 'Package is missing _rels/.rels' }

        $reader = New-Object System.IO.StreamReader($relsEntry.Open())
        try { $relsXml = $reader.ReadToEnd() } finally { $reader.Dispose() }

        if ($relsXml -notmatch 'customUI/customUI14\.xml') {
            $relationship =
                '<Relationship Id="rIdQrLabelsUI" ' +
                'Type="http://schemas.microsoft.com/office/2007/relationships/ui/extensibility" ' +
                'Target="customUI/customUI14.xml"/>'
            $relsXml = $relsXml -replace '</Relationships>', "$relationship</Relationships>"

            $relsEntry.Delete()
            $newRels = $zip.CreateEntry('_rels/.rels')
            $relsWriter = New-Object System.IO.StreamWriter($newRels.Open())
            try { $relsWriter.Write($relsXml) } finally { $relsWriter.Dispose() }
        }
    }
    finally {
        $zip.Dispose()
    }
}

# --- Report ----------------------------------------------------------------

$info = Get-Item $OutputPath
Write-Host ''
Write-Host 'Build complete.' -ForegroundColor Green
Write-Host ("  {0}  ({1:N0} bytes)" -f $info.FullName, $info.Length)
Write-Host ''
Write-Host 'Before using this add-in on a bench machine:' -ForegroundColor Yellow
Write-Host '  1. Sign it with your organisation''s code-signing certificate.'
Write-Host '     An unsigned add-in requires macro settings that also permit'
Write-Host '     every other macro the user encounters.'
Write-Host '  2. Install it, then run "Run self-test" from the QR Labels tab.'
Write-Host '     Do not print labels if the self-test fails.'
Write-Host '  3. Work through docs/VALIDATION.md, including the print alignment'
Write-Host '     and scan-verification checks with your actual label stock,'
Write-Host '     printer and scanner.'
