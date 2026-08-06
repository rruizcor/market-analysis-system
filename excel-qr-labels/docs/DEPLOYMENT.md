# Deployment

## Why the `.xlam` is not in the repository

The add-in is built from source and the binary is deliberately not committed. An
Office file is a zip archive containing compiled VBA — a change to the code
inside it is invisible in a diff. Building from source means the modules that
reach a bench workstation are the modules that were reviewed.

`build/` is git-ignored.

---

## 1. Build (developer machine, Windows with Excel)

```powershell
# Regenerate the modules derived from the validated reference encoder.
python tools\make_vba_tables.py
python tools\make_vba_vectors.py

# Prove the reference and the payload rules still hold.
python -m pytest
python tools\check_vba.py

# Assemble the add-in and inject the ribbon.
powershell -ExecutionPolicy Bypass -File tools\Build-Addin.ps1
```

Output: `build\QRSpecimenLabels.xlam`.

The build script needs **Trust access to the VBA project object model**
(Excel → File → Options → Trust Center → Trust Center Settings → Macro
Settings). This is a build-machine setting only.

> Do not enable it on bench workstations. It lets any macro rewrite any other
> macro, including this add-in's encoder, which would silently defeat the
> self-test.

### Manual build

If scripting Excel is not permitted on your build machine:

1. New workbook → Alt+F11 to open the VBA editor.
2. File → Import File, once per `.bas` in `src/vba/`. Import all eleven.
3. Rename the project to `QRSpecimenLabels` in the Properties pane.
4. Save As → **Excel Add-In (*.xlam)**.
5. The custom ribbon tab requires injecting `src/ribbon/customUI14.xml` into the
   package; without it the macros still work from the Macro dialog
   (Alt+F8 → `RunAllSelfTests`, `GenerateLabelsFromSelection`, and so on). Either
   inject it with the Custom UI Editor for Microsoft Office, or run
   `Build-Addin.ps1` on a machine where it is permitted.

---

## 2. Sign it

Sign the `.xlam` with your organisation's code-signing certificate before
distributing it.

This is not bureaucracy. The alternative is telling users to enable macros
broadly, which enables every *other* macro they ever receive — an attack path far
worse than the one you are trying to close. With a signed add-in and the
certificate in Trusted Publishers, you can leave macro settings at "Disable all
macros except digitally signed macros".

```powershell
# Using signtool from the Windows SDK
signtool sign /n "Your Organisation" /fd SHA256 /tr http://timestamp.digicert.com `
    /td SHA256 build\QRSpecimenLabels.xlam
```

Timestamp it (`/tr`), or the signature stops validating when the certificate
expires.

---

## 3. Install on a workstation

1. Copy the signed `.xlam` to a **read-only** location. A per-machine path such
   as `C:\Program Files\YourLab\QRSpecimenLabels.xlam` or a read-only network
   share is right; the operator must not be able to modify it. An add-in the
   operator can edit is an add-in whose validation means nothing.
2. Add the publisher certificate to Trusted Publishers (Group Policy is the
   sane way to do this at scale).
3. Excel → File → Options → Add-ins → Manage: Excel Add-ins → Go → Browse →
   select the `.xlam` → tick it.
4. Confirm the **QR Labels** ribbon tab appears.
5. Ribbon → **Settings**. Set at least:
   - the label geometry for your stock (see `docs/LABEL-GEOMETRY.md`);
   - `AuditLogDirectory`, to a directory the operator can append to but not
     rewrite;
   - `ZplDotsPerMm` and `ZplPrinterPort` if using a thermal label printer.
6. Ribbon → **Audit log status**. Confirm it is writable and points where you
   intended.
7. Ribbon → **Run self-test**. It must pass.
8. Work through `docs/VALIDATION.md` Parts 2 and 3.

### Trusted Locations

Excel's Trusted Locations feature exists so files in a given folder bypass macro
warnings. Use it sparingly and never for a user-writable folder such as
`Documents` or `Downloads` — that turns the whole folder into a macro-execution
zone. A signed add-in in a read-only location is the better arrangement.

---

## 4. Audit log directory permissions

The intent is append-only: the operator can add entries but cannot rewrite
history.

On Windows, grant the operators group:

- `Traverse folder / Execute file`
- `Create files / Write data`
- `Write attributes`, `Write extended attributes`

and explicitly **deny** `Delete`, `Delete subfolders and files`, and
`Change permissions`. Do not grant `Write` wholesale, which includes
overwriting.

This is imperfect — a determined user with local admin can still change it — but
it defeats casual alteration, and combined with the hash chain it makes
alteration detectable. If you have a SIEM or a central log collector, ship the
files there; a log that exists only on the machine that wrote it will not survive
the incident you want it for.

---

## 5. Macro security posture

| Setting | Recommendation |
|---|---|
| Macro settings | "Disable all macros except digitally signed macros" |
| Trusted Publishers | Contains your code-signing certificate |
| Trust access to the VBA project object model | **Off** on bench machines |
| Trusted Locations | Only read-only, admin-controlled paths |
| Add-in file permissions | Read-only for operators |

---

## 6. macOS

The encoder, payload rules, audit log and sheet layout are portable and work in
Excel for Mac. Two parts do not:

- **ZPL raw printing** (`modZPL.SendZplToPort`) writes to a Windows printer share
  or port. On macOS, use `SaveZplToFile` and send the file with `lpr`, or use
  sheet mode.
- **The UTC offset** in audit timestamps is read via WMI, which is
  Windows-only. On macOS the offset is omitted rather than guessed, so
  timestamps are local time without an offset. If you run a mixed fleet, note
  this in your audit-review procedure so timestamps are not compared naively
  across platforms.

macOS also sandboxes file access differently; grant Excel access to the audit log
directory when prompted, and confirm with **Audit log status** rather than
assuming.

---

## 7. Updating

1. Make the change in `src/vba/` (or in `tools/qr_reference.py` and regenerate).
2. `python -m pytest && python tools/check_vba.py`
3. Rebuild, re-sign, redeploy.
4. Re-run `docs/VALIDATION.md` Part 2 on every workstation. Re-run Part 3 if
   anything touching geometry, error correction or the encoder changed.
5. Record the new build in the validation record.

If you change `tools/qr_reference.py`, you **must** regenerate `modQRTables.bas`
and `modQRVectors.bas`. Otherwise the self-test compares the new encoder against
old expectations and will fail — which is the intended behaviour, but confusing
if you have forgotten the generation step.

---

## 8. Uninstalling

1. Untick the add-in in Excel → Options → Add-ins.
2. Delete the `.xlam`.
3. **Retain the audit log** for your retention period (six years under
   §164.316(b)(2)(i)). Do not delete it with the add-in.
4. If the workstation is being disposed of or redeployed, follow your media
   sanitisation procedure — the workbook, its AutoRecover files, and any saved
   ZPL files all contain identifiers.
