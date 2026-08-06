# Validation

A labelling system has two ways to fail that both end with the wrong answer on a
tube:

1. **The encoder is wrong.** The symbol is a plausible-looking square of black
   and white that decodes to something other than what you asked for, or does
   not decode at all. This failure is invisible to the eye.
2. **The print is wrong.** The encoder is perfect, but the modules are too small,
   the printer is misaligned, the label stock is wrong, or the scanner cannot
   read that combination.

Different evidence is needed for each. Software testing addresses the first and
cannot say anything about the second; only a real scan of a real printed label
addresses the second.

---

## Part 1 — Encoder validation (done in this repository)

### 1.1 The reference encoder

`tools/qr_reference.py` implements ISO/IEC 18004 for versions 1–10 and is the
executable specification for the VBA. `tests/test_qr_reference.py` validates it
three independent ways:

| Evidence | What it covers |
|---|---|
| **ISO/IEC 18004 worked examples** | Reed–Solomon output, data codewords, format-information and version-information bit strings, pinned to published values. |
| **Byte-exact agreement with `python-qrcode`** | Every supported version (1–10) × all four error-correction levels × all eight mask patterns × numeric, alphanumeric and byte modes, plus a randomised fuzz sweep. An independently written encoder agreeing module-for-module is strong evidence neither is wrong. |
| **Decode round-trip through OpenCV** | Proves a decoder actually reads the symbol, including at low print scales and with a damaged patch inside the error-correction budget. |

Mask-penalty scoring is validated separately against `python-qrcode`'s scorer,
because the byte-exact tests always *supply* a mask and so cannot catch a scoring
bug on their own.

Run it:

```bash
cd excel-qr-labels
pip install -r requirements-dev.txt
python -m pytest
```

### 1.2 Bugs this validation actually caught

Recorded because they are exactly the failures that would otherwise have reached
a tube, and because they justify the effort:

- **Both format-information copies wrote their vertical strips in reverse.** The
  symbol looked completely normal. The format bits encode which mask pattern was
  applied, so a decoder unmasked with the wrong pattern — some symbols failed to
  decode, others were readable only at certain scales. Caught by byte-exact
  comparison against an independent encoder, and confirmed by the decode
  round-trip.
- **Mask penalty rule 4 floored the dark-module percentage before measuring its
  deviation from 50%.** This shifted the step boundary for ratios below 50% and
  selected a different mask than the standard requires. Caught by comparing
  penalty scores directly against a reference scorer.

Both produced output that a human inspecting the label would have accepted.

### 1.3 The payload rules

`tests/test_payload_reference.py` validates:

- **Check character** — exhaustive sweeps confirming every single-character
  substitution and every adjacent transposition is detected, for a set of
  realistic identifiers. ISO/IEC 7064 MOD 37,36 guarantees 100% detection of
  both, so anything less means the implementation is wrong.
- **PHI screen** — both that it fires on direct identifiers and that it stays
  quiet on ordinary accession numbers. The false-positive half is tested as
  carefully as the true-positive half; it caught a rule that rejected the
  perfectly ordinary accession number `26-0001-D125` for containing nine digits.
- **Length caps** — that every generated payload fits QR version 2 at ECC Q, so
  a payload the add-in produces can always be printed legibly.

### 1.4 Static checks on the VBA

The VBA project cannot be compiled without Excel, so `tools/check_vba.py`
catches what a compile would: unbalanced blocks, calls to procedures that do not
exist, undeclared variables, missing `Option Explicit`, duplicate procedure names
across modules.

```bash
python tools/check_vba.py
```

**These checks are necessary and not sufficient.** They say nothing about
whether the encoder is correct.

### 1.5 What is NOT validated in this repository

State this plainly in your validation record:

> The VBA encoder has not been executed in Excel by the authors of this
> repository. It is a hand port of a validated reference implementation, checked
> statically, and verified at run time by `modSelfTest` against vectors frozen
> from that reference. The in-Excel self-test in Part 2 is therefore a **required
> step**, not a formality.

---

## Part 2 — Installation qualification (per workstation)

Do this on **every** workstation that will print labels, and again after any
Excel update, add-in rebuild or module change.

### IQ-1: Encoder self-test

1. Open Excel with the add-in installed.
2. Ribbon → **QR Labels** → **Run self-test**.
3. Record the result.

A pass confirms 23 symbols matched their expected modules exactly, covering QR
versions 1–10, all four error-correction levels, all eight mask patterns, and
numeric, alphanumeric and byte modes; that the check-character implementation
agrees with the reference and detects every substitution and adjacent
transposition; and that the PHI screen and payload limits behave as specified.

**If it fails, stop.** Do not print labels. Do not "try it and see". A failing
encoder is a mislabelling hazard. Rebuild the add-in from source, re-run
`python tools/check_vba.py` and `python -m pytest`, and escalate if the failure
persists.

The self-test is session-scoped by design: reopening Excel re-imports and
re-JITs the project, so yesterday's pass says nothing about today's state.
Label generation refuses to run until it has passed in the current session
(`RequireSelfTest`, on by default).

### IQ-2: Audit log

1. Ribbon → **Audit log status**.
2. Confirm the path is the intended append-only directory, that the log is
   writable, and that the hash chain verifies.
3. Confirm the operator name recorded is the individual's own account, not a
   shared login.

### IQ-3: Configuration

Ribbon → **Settings**. Record every value in the validation record. At minimum
confirm `LabelWidthMm`, `LabelHeightMm`, `LabelsAcross`, `LabelsDown`,
`ErrorCorrectionLevel`, `MinModuleSizeMm`, `AuditLogDirectory`, and — for thermal
printers — `ZplDotsPerMm`.

---

## Part 3 — Operational qualification (per label stock / printer / scanner)

This is the part that software cannot do for you. Repeat it whenever **any** of
label stock, printer, printer settings, scanner, or label geometry changes.

### OQ-1: Print alignment

1. Select 10–20 representative rows and use **Lay out sheet**.
2. Print **one sheet on plain paper**. Set scaling to **100%** — not "fit to
   page". Scaling resizes every module and can make an entire sheet unreadable.
3. Hold the plain-paper sheet against a sheet of labels, against the light.
4. Confirm every symbol sits inside its label with its full quiet zone, top row
   to bottom row. Drift that is invisible at the top of the sheet is obvious at
   the bottom.
5. If it drifts, adjust `MarginLeftMm`, `MarginTopMm`, `GapXMm`, `GapYMm` from
   the label manufacturer's datasheet and repeat.

### OQ-2: Scan verification

For a sheet printed on **actual label stock**:

1. Ribbon → **Verify a scan**.
2. Scan the symbol into the box — do not type it. Enter the identifier the label
   should carry.
3. Repeat for: the **first** label, the **last** label, one from the **middle**,
   and one from each **corner** of the sheet.
4. All must pass. A single failure means the sheet is quarantined and the cause
   found before printing again.

### OQ-3: Damage tolerance

This is the test that predicts whether labels will still read in two years.

1. Apply four labels to tubes of the type you actually use.
2. Subject them to what your workflow does: at least a freeze–thaw cycle at your
   storage temperature, and handling with gloved hands. If tubes are stored in
   liquid nitrogen vapour phase, or go through a centrifuge or a water bath,
   include that.
3. Re-scan all four.
4. Confirm they still read, and that the human-readable text is still legible.

If labels fail here, the usual causes are label stock not rated for the
temperature, an adhesive not rated for cryo application, or a module size with
no margin. Check `docs/LABEL-GEOMETRY.md`.

### OQ-4: Refusal behaviour

Confirm the safety interlocks actually engage. Each of these must be **refused**,
with a message explaining why:

| Test | Expected |
|---|---|
| A row with a blank case number | Refused; nothing printed |
| A row with `26*0001` | Refused for a disallowed character |
| A payload of 25 characters | Refused for length |
| A payload of `123-45-6789` | Refused by the PHI screen |
| A payload of `1980-01-31` | Refused by the PHI screen |
| Set `LabelHeightMm` to 4, then generate | Refused: module size below the floor |
| One invalid row among nine valid ones | **Nothing at all is printed** |

That last one matters most. Printing the valid rows and skipping the invalid one
shifts every subsequent label out of step with the operator's list.

### OQ-5: Check character at the bench

1. Print a label and note its identifier, e.g. `26-0001-D1N`.
2. Ribbon → **Verify a scan**, and *type* a deliberately altered version —
   change one character, e.g. `26-0001-D1M`.
3. Confirm it is **rejected**.

This demonstrates to the staff who will use the system that the check character
does something, which is what makes them trust it rather than work around it.

---

## Part 4 — Performance qualification

Run one full day of real work in parallel with your existing labelling method,
comparing every label. Then:

- Review the audit log for the day. Confirm every batch appears, with the right
  operator, and that the hash chain verifies.
- Confirm no label carries a patient identifier.
- Confirm the manual fallback procedure was available and understood.

---

## Validation record

Keep this with your CLIA/CAP documentation and reference it from your HIPAA risk
analysis.

| Field | Value |
|---|---|
| System | QR Specimen Labels add-in |
| Add-in version / build date | |
| Source commit | |
| Excel version | |
| Workstation(s) | |
| Label stock (manufacturer, part number, temperature rating) | |
| Printer (model, dpi, driver/mode) | |
| Scanner (model, firmware) | |
| Configuration values (IQ-3) | |
| IQ-1 self-test result and date | |
| IQ-2 audit log result | |
| OQ-1 alignment result | |
| OQ-2 scan verification result | |
| OQ-3 damage tolerance result | |
| OQ-4 refusal behaviour result | |
| OQ-5 check character result | |
| PQ parallel-run result | |
| Deviations and justifications | |
| Performed by / date | |
| Reviewed and approved by / date | |

## Re-validation triggers

Re-run Part 2 (IQ) after: an add-in rebuild, any VBA module change, an Excel
version update, a new workstation.

Re-run Part 3 (OQ) after: a change of label stock, printer, printer driver or
print mode, scanner, or any change to label geometry, error-correction level or
`MinModuleSizeMm`.
