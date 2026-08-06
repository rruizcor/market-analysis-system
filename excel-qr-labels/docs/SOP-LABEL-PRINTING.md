# SOP: Printing QR labels for DNA/RNA extraction tubes

**Template — adapt to your laboratory and have it approved through your normal
document-control process before use.**

| | |
|---|---|
| Document ID | |
| Version / effective date | |
| Author | |
| Approved by | |
| Review due | |

---

## 1. Purpose

To print QR-coded labels for tubes used in DNA and RNA extraction, so that
specimens are traceable without exposing patient information on the tube.

## 2. Scope

All staff who print specimen labels using the QR Specimen Labels Excel add-in.

## 3. The rule that matters most

> **Labels carry the accession number only.**
>
> Never put a patient name, date of birth, medical record number, or any other
> patient identifier into a label. A QR code is not encryption — any phone reads
> it in a second. A label goes wherever the tube goes, for as long as the tube
> exists.

If you believe a label needs more information, stop and raise it with the
laboratory manager. Do not work around the software's refusals.

## 4. Materials

- Labelling workstation with the QR Specimen Labels add-in installed
- Approved label stock: ______________________ (manufacturer, part number,
  temperature rating)
- Approved printer: ______________________
- Approved barcode scanner: ______________________

Only the approved combination may be used. Substituting label stock, printer or
scanner invalidates the validation study and requires re-validation
(`docs/VALIDATION.md`).

## 5. Procedure

### 5.1 Start of session — every session

1. Log in with **your own** account. Never use a shared login: the audit log
   records who printed each label, and a shared login makes that record useless.
2. Open Excel and the specimen workbook.
3. Ribbon → **QR Labels** → **Run self-test**.
   - **PASS** → continue.
   - **FAIL** → **stop**. Do not print labels. Notify the laboratory manager and
     use the manual fallback procedure (§7).

The self-test must be run once per Excel session. Label printing is blocked until
it passes.

### 5.2 Prepare the list

4. Enter or locate the rows to label. The add-in reads only three columns, in
   this order:

   | Column | Contents | Required |
   |---|---|---|
   | 1 | Case number, e.g. `26-0001` | Yes |
   | 2 | Aliquot code, e.g. `D1` (DNA aliquot 1), `R1` (RNA aliquot 1) | No |
   | 3 | Copies, e.g. `2` | No, defaults to 1 |

5. Select those rows. Columns holding names, dates of birth or record numbers are
   never read, but select only the identifier columns as a matter of habit.

### 5.3 Produce the labels

**Sheet-fed labels:**

6. Ribbon → **Lay out sheet**.
7. If any row is rejected, fix every reported problem and repeat. Nothing is
   printed until all rows are valid — this is deliberate, so that label 7 can
   never end up on tube 8.
8. Print **one sheet on plain paper** with scaling at **100%** (never "fit to
   page").
9. Hold the plain-paper sheet against a sheet of labels, against the light, and
   confirm every symbol sits inside its label.
10. If alignment is good, print onto label stock.

**Thermal label printer:**

6. Ribbon → **Send to label printer**.
7. Confirm the count and the first and last identifiers shown in the dialog
   before proceeding.

### 5.4 Verify before applying — do not skip this

11. Ribbon → **Verify a scan**.
12. Scan (do not type) the **first** label. Enter the identifier it should carry.
13. Repeat for the **last** label of the batch.
14. Both must pass.
    - **PASS** → apply labels to tubes.
    - **FAIL** → quarantine the whole printed sheet, do not apply any of it, and
      notify the laboratory manager. Record the event.

This is the only step that proves the print, the label stock and the scanner all
agree.

### 5.5 Apply and record

15. Apply labels to tubes, working down the list in the same order as the sheet.
    Label one tube at a time; do not peel a strip of labels and apply them later
    from memory.
16. For cryo labels, apply to a clean dry tube at room temperature and press
    firmly for the time the manufacturer specifies. Adhesive applied to a cold or
    damp tube will lift in the freezer.
17. Confirm each applied label against the worksheet row before moving to the
    next tube.

### 5.6 End of session

18. Ribbon → **Remove label sheet**. It contains specimen identifiers and is only
    a print rendering.
19. Save and close the workbook. Lock the workstation.
20. Put misprinted sheets, alignment test prints and part-used label sheets into
    **secure shred**. They carry accession identifiers and are not ordinary
    recycling.

---

## 6. If something goes wrong

| Situation | Action |
|---|---|
| Self-test fails | Stop. Do not print. Notify the laboratory manager. Use §7. |
| A row is rejected | Fix the data. Do not edit the payload to get past the check. |
| "Refusing to encode …" | The identifier looks like patient information. Do not override. Escalate. |
| Module size / unscannable warning | The label is too small for that identifier. Do not force it. Escalate; a shorter identifier or larger label is needed. |
| Scan verification fails | Quarantine the entire printed sheet. Do not apply any label from it. Record and escalate. |
| Audit log cannot be written | Stop printing. Record the batch manually. Notify IT — an unlogged print cannot be reconstructed later. |
| Label found unreadable on an existing tube | Do **not** guess the identifier. Follow your specimen-identification discrepancy procedure. |
| Wrong label applied to a tube | Follow your specimen misidentification / non-conformance procedure immediately. Do not simply relabel. |

## 7. Manual fallback

If the workstation, printer or self-test is unavailable:

1. Use pre-printed sequential labels from the controlled stock held at
   ______________________.
2. Record the mapping from pre-printed number to accession number in the paper
   log held at ______________________.
3. Notify the laboratory manager and record the downtime.
4. Reconcile the paper log into the workbook once the system is available again.

## 8. Records

| Record | Where kept | Retention |
|---|---|---|
| Audit log (automatic) | ______________________ | 6 years |
| Validation record | ______________________ | Per policy |
| Scan verification results | ______________________ | Per policy |
| Non-conformance reports | ______________________ | Per policy |

## 9. Training

Before working unsupervised, staff must demonstrate:

- [ ] Logging in with their own account and running the self-test
- [ ] Producing a sheet and checking alignment on plain paper
- [ ] Performing scan verification on the first and last label
- [ ] Correctly responding to a self-test failure
- [ ] Correctly responding to a failed scan verification
- [ ] Stating the rule that labels carry the accession number only, and why
- [ ] Locating and using the manual fallback procedure

| Name | Trained by | Date | Competency confirmed |
|---|---|---|---|
| | | | |

## 10. Related documents

- `docs/HIPAA-COMPLIANCE.md` — safeguards and design rationale
- `docs/VALIDATION.md` — validation protocol and record
- `docs/LABEL-GEOMETRY.md` — label sizing and identifier length
- `docs/DEPLOYMENT.md` — build, signing and installation
