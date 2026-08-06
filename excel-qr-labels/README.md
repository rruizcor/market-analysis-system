# QR Specimen Labels — a local Excel add-in for DNA/RNA extraction tube labels

An Excel add-in that generates QR-coded labels for specimen tubes from case
information in a worksheet, and prints them onto small square cryo labels.

Everything runs **locally**. The QR encoder is implemented in VBA and makes no
network calls, writes no temporary files, and has no external dependencies — so
generating a label never transmits a specimen identifier anywhere.

> **Start with [`docs/HIPAA-COMPLIANCE.md`](docs/HIPAA-COMPLIANCE.md).** It
> explains the two decisions the whole design rests on, and the safeguards you
> need around the software. Software alone does not make a system compliant.

---

## The two decisions that matter

**1. Labels carry an internal accession identifier and nothing else.** No name,
no date of birth, no medical record number. A label on a tube is readable by
everyone who ever sees that tube, for as long as the specimen exists. A QR code
is not encryption — any phone decodes it in a second, so encoding PHI in a symbol
discloses it exactly as much as printing it in words.

**2. The encoder is local.** The obvious way to add QR codes to Excel is to call
a web API or install a store add-in. Either transmits the identifier to a third
party, which is a disclosure of PHI requiring a Business Associate Agreement that
no free QR service will sign. Writing the encoder means label generation is not a
disclosure at all.

The cost of decision 2 is that the encoder has to be *correct*. See
[Validation](#validation).

---

## What it does

- Builds a payload from a case number plus an optional aliquot code
  (`26-0001-D1N`), with an ISO/IEC 7064 MOD 37,36 check character that detects
  every single-character substitution and every adjacent transposition.
- Screens payloads and refuses anything shaped like a direct patient identifier.
- Encodes QR symbols offline (ISO/IEC 18004, versions 1–10, all four
  error-correction levels).
- Lays labels out on a worksheet sized to your label stock, as vector shapes so
  they stay sharp at any printer resolution — or emits ZPL for a thermal label
  printer.
- Refuses to draw a symbol whose printed modules would be too small to scan.
- Prints human-readable text alongside every symbol, so a failed scanner does not
  mean a lost specimen.
- Writes an append-only audit log with a tamper-evident hash chain.
- Verifies itself against frozen test vectors before it will print anything.

## What it is not

- Not a LIMS. A spreadsheet is a weak system of record for specimen tracking. This
  is a labelling front-end and a reasonable bridge when a LIMS is not available.
- Not a compliance product. It supplies technical safeguards; the administrative
  and physical ones are yours.
- Not validated for your bench. The encoder is validated here; the print, the
  label stock and the scanner are not, and cannot be. See
  [`docs/VALIDATION.md`](docs/VALIDATION.md).

---

## Quick start

```powershell
# 1. Regenerate the modules derived from the validated reference encoder
python tools\make_vba_tables.py
python tools\make_vba_vectors.py

# 2. Prove the reference implementation and payload rules still hold
pip install -r requirements-dev.txt
python -m pytest
python tools\check_vba.py

# 3. Build the add-in (Windows + Excel; see docs/DEPLOYMENT.md for the
#    Trust Center setting this needs)
powershell -ExecutionPolicy Bypass -File tools\Build-Addin.ps1
```

Then sign the add-in, install it, and work through
[`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) and
[`docs/VALIDATION.md`](docs/VALIDATION.md).

### Using it

Ribbon tab **QR Labels**, in workflow order:

| Button | What it does |
|---|---|
| **Run self-test** | Verifies the encoder against frozen vectors. Printing is blocked until this passes in the current Excel session. |
| **Verify a scan** | Scan a printed label and confirm it reads back correctly. |
| **Lay out sheet** | Lays out labels for the selected rows on a printable sheet. |
| **Send to label printer** | Sends the batch to a ZPL label printer. |
| **Remove label sheet** | Deletes the generated sheet, which carries identifiers. |
| **Audit log status** | Shows the log location and verifies its hash chain. |
| **Settings** | Label geometry, error-correction level, printer, audit log path. |

Input is the first three columns of your selection:

| Column | Contents | Required |
|---|---|---|
| 1 | Case number, e.g. `26-0001` | Yes |
| 2 | Aliquot code, e.g. `D1`, `R1` | No |
| 3 | Copies | No (defaults to 1) |

Nothing else is read — a worksheet's adjacent columns very often hold names and
dates of birth, and this add-in never reaches into them.

---

## Validation

The encoder is the part that has to be trustworthy, because a wrong symbol looks
exactly like a right one.

`tests/test_qr_reference.py` validates the reference encoder three independent
ways: against **ISO/IEC 18004 worked examples**; **byte-for-byte against
`python-qrcode`**, an independently written encoder, across every supported
version × error-correction level × mask pattern × encoding mode; and through a
**decode round-trip** including a damaged-symbol case.

This caught two real bugs while the encoder was being written, both of which
produced symbols that looked entirely normal:

- Both format-information copies wrote their vertical strips in reverse, which
  advertises the wrong mask pattern, so decoders unmask incorrectly.
- Mask penalty rule 4 floored the dark-module percentage before measuring its
  deviation from 50%, shifting the step boundary and selecting the wrong mask.

`tests/test_payload_reference.py` validates the check character with exhaustive
substitution and transposition sweeps, and validates the PHI screen in **both
directions** — a screen that rejects ordinary accession numbers gets switched off
within a week, so its false-positive behaviour is tested as carefully as its
true-positive behaviour. That test caught a rule which rejected the perfectly
normal accession number `26-0001-D125` for containing nine digits.

**The VBA has not been executed in Excel by this repository's authors.** It is a
hand port of the validated reference, checked statically by
`tools/check_vba.py`, and verified at run time by `modSelfTest` against vectors
frozen from the reference. Running the in-Excel self-test is a required
deployment step, not a formality — see
[`docs/VALIDATION.md`](docs/VALIDATION.md) §1.5.

---

## Layout

```
excel-qr-labels/
├── src/
│   ├── vba/
│   │   ├── modQREncode.bas     QR encoder (port of tools/qr_reference.py)
│   │   ├── modQRTables.bas     GENERATED  ISO block-structure tables
│   │   ├── modQRVectors.bas    GENERATED  frozen self-test vectors
│   │   ├── modPayload.bas      payload construction, PHI screen, check character
│   │   ├── modQRRender.bas     vector rendering and module-size enforcement
│   │   ├── modLabelSheet.bas   sheet layout and all-or-nothing runs
│   │   ├── modZPL.bas          ZPL output for thermal label printers
│   │   ├── modAudit.bas        append-only audit log with hash chain
│   │   ├── modConfig.bas       settings
│   │   ├── modSelfTest.bas     in-Excel verification, gates printing
│   │   └── modUI.bas           ribbon callbacks and operator messages
│   └── ribbon/customUI14.xml   ribbon definition
├── tools/
│   ├── qr_reference.py         reference encoder — the spec for the VBA
│   ├── payload_reference.py    reference payload rules
│   ├── make_vba_tables.py      generates modQRTables.bas
│   ├── make_vba_vectors.py     generates modQRVectors.bas
│   ├── check_vba.py            static checks for the VBA modules
│   └── Build-Addin.ps1         assembles and packages the .xlam
├── tests/                      validation suites
└── docs/
    ├── HIPAA-COMPLIANCE.md     safeguards and design rationale  ← start here
    ├── LABEL-GEOMETRY.md       label sizing and identifier length
    ├── VALIDATION.md           IQ/OQ/PQ protocol and record
    ├── DEPLOYMENT.md           build, signing, installation
    └── SOP-LABEL-PRINTING.md   bench SOP template
```

The generated modules exist so the ISO block-structure tables and the expected
symbols cannot drift from the validated reference. Regenerate them after any
change to `tools/qr_reference.py`; do not hand-edit them.

## Requirements

- **Runtime:** Excel for Windows or Mac with macros enabled. No add-in
  references, no internet access. (`modZPL.SendZplToPort` and audit UTC offsets
  are Windows-only — see [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) §6.)
- **Development:** Python 3.11+ for the validation suite and generators; Windows
  with Excel for `Build-Addin.ps1`.
