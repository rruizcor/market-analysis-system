# Building this in a HIPAA-compliant way

This is the design rationale and the control set for the QR specimen-labelling
add-in. It is written for the person who has to defend the system to a Privacy
Officer, and for whoever maintains it next.

**Scope and limits of this document.** This is engineering guidance, not legal
advice. HIPAA compliance is a property of your organisation's policies,
workforce, contracts and risk analysis — not of a piece of software. No add-in
can make you compliant, and this one does not claim to. What software can do is
avoid creating new exposure and provide the technical safeguards the Security
Rule requires. Have your Privacy Officer and Security Officer review this before
the system goes into use, and record their sign-off in your risk analysis.

---

## 1. The decision that matters most: nothing identifying goes on the label

Every other control here is secondary to this one.

A label on a cryovial is readable by everyone who ever handles or sees that tube:
the person at the bench, whoever moves racks between freezers, couriers,
maintenance staff, a visitor with a phone, anyone who opens the wrong box. It
stays on the tube for as long as the specimen exists, which for a biobanked
extract can be decades. It leaves your building whenever the specimen does.

So the label carries an **internal accession identifier and nothing else**.
Patient name, date of birth, medical record number, ordering provider,
diagnosis, and collection date stay in the access-controlled workbook. They are
never encoded and never printed.

This is the Privacy Rule's minimum-necessary standard (45 CFR 164.502(b),
164.514(d)) applied to a physical object. It is also just good laboratory
practice: it is the same reason clinical labs have used accession numbers rather
than names on tubes for decades.

### A QR code is not a privacy measure

This misconception causes real breaches, so it is worth stating plainly:

> A QR symbol is a machine-readable rendering of plain text. Any phone will
> decode it in under a second, with no key and no special software. Encoding
> PHI in a QR code discloses it exactly as much as printing it in words —
> it merely makes the disclosure harder for *you* to notice.

If you would not print it on the label in letters, do not put it in the symbol.

### How the code enforces this

`src/vba/modPayload.bas` is the control point:

- The payload is assembled only from a case number and an aliquot code. The
  label-generation routine reads **only the first three columns** of the
  operator's selection (case number, aliquot, copies) and never reaches into
  adjacent columns, which in a real worksheet very often hold names and dates of
  birth.
- `ScreenPayloadForPhi` refuses payloads shaped like direct identifiers:
  Social Security numbers, telephone numbers, dates, and anything containing
  tokens such as `MRN`, `DOB`, `NAME`, `PATIENT`.
- Payloads are restricted to `A–Z`, `0–9`, `-` and `.`, and capped at 20
  characters.

The screen is a **backstop against a mis-mapped column, not a classifier**. It
cannot recognise a surname it has never seen, and it does not try. The real
control is that the payload is built from identifier fields only.

One design note that matters for the control's survival: the numeric-shape rules
apply only to payloads containing no letters. This is deliberate. The accession
number `26-0001-D125` contains nine digits, and an earlier version of the screen
rejected it as SSN-shaped. A safeguard that blocks routine bench work gets
switched off within a week — so a false positive here is not a minor annoyance,
it is how the control dies. See `tests/test_payload_reference.py`, which tests
the false-positive behaviour as carefully as the true-positive behaviour.

### The accession number is still PHI

Do not conclude from the above that the workbook is de-identified. Under
§164.514(b)(2)(i)(R), "any other unique identifying number, characteristic, or
code" is one of the eighteen identifiers that Safe Harbor de-identification
requires you to remove. Your lab holds the key linking accession numbers to
patients, so for you the accession number is PHI, and:

- the workbook is ePHI and needs the full safeguard set below;
- the audit log is ePHI, because it contains accession identifiers;
- the printed labels are PHI on a physical medium, and label waste needs
  controlled disposal (§164.310(d)(2)(i)).

What minimising the label buys you is that the *tube* discloses far less to the
many people who see it, and a lost or stolen tube is much less damaging than one
labelled with a name and date of birth.

---

## 2. Why the encoder is local

The add-in encodes QR symbols entirely in VBA, in memory, on the workstation. It
makes no network calls, writes no temporary files, and has no external
dependencies.

This is not incidental — it is the second most important decision in the design.

The obvious way to add QR codes to Excel is to call a web service:
`https://some-qr-api.example/?data=26-0001-D1`, or install an add-in from the
Office Store that does so behind the scenes. Either one **transmits the specimen
identifier to a third party**. That is a disclosure of PHI. It requires a
Business Associate Agreement with that provider (§164.502(e), §164.308(b)), and
essentially no free QR API will sign one. The identifier also then lives in that
provider's web server logs, indefinitely, outside your control.

The same applies to:

- browser-based QR generators, even ones that claim to work "client-side" — you
  cannot verify that from the bench, and a future version can change;
- Office Store add-ins, unless you have read what they transmit and hold a BAA;
- any "cloud" or "AI" label service.

Because the encoder here is local, **generating a label is not a disclosure at
all**. There is no BAA to negotiate and no third-party log to worry about. That
is worth the several hundred lines of encoder code.

The cost of writing your own encoder is that it has to be correct, which is why
`tests/test_qr_reference.py` validates it against ISO/IEC 18004 worked examples,
byte-for-byte against an independently written encoder across every supported
version, error-correction level, mask pattern and encoding mode, and through a
decode round-trip. Two real bugs were found this way while the encoder was being
written — both of which produced symbols that looked perfectly normal and would
have scanned wrong. See `docs/VALIDATION.md`.

**If you ever replace this module with a web service, you have changed the
compliance posture of the whole system.** That is a decision for your Security
Officer, not a refactor.

---

## 3. Administrative safeguards (45 CFR 164.308)

Software cannot supply these. They are listed because a technical control set
without them is not compliance.

| Requirement | What you need to do |
|---|---|
| **Risk analysis** §164.308(a)(1)(ii)(A) | Add this system to your risk analysis: the workbook, the workstation, the add-in, the printer, the print path, the audit log, and the physical labels. Record the module-size and scanner validation as a patient-safety control, not just an IT one. |
| **Risk management** §164.308(a)(1)(ii)(B) | Document decisions made here, especially any you deviate from (for example lowering `MinModuleSizeMm`, or disabling `RequireSelfTest`). |
| **Sanction policy** §164.308(a)(1)(ii)(C) | Cover the specific misuse this system enables: putting patient identifiers into the label payload. |
| **Information system activity review** §164.308(a)(1)(ii)(D) | Someone must actually read the audit log periodically. An unread log satisfies nothing. Include the hash-chain verification (ribbon → *Audit log status*). |
| **Workforce training** §164.308(a)(5) | Train on two points specifically: (a) the payload must never contain patient identifiers, and (b) a failed self-test or failed scan verification means stop, not "carry on and check later". |
| **Business Associate Agreements** §164.308(b) | Needed for any vendor who can reach the workbook, the workstation or the print path — managed IT, remote support, cloud backup of the folder holding the workbook. Not needed for the encoder, because it is local. |
| **Contingency plan** §164.308(a)(7) | Labelling is on the critical path for specimen processing. Have a documented manual fallback (pre-printed sequential labels plus a paper log) for when the workstation or printer is down. |

---

## 4. Physical safeguards (45 CFR 164.310)

- **Workstation siting** §164.310(b)–(c). The labelling workstation shows
  identifiers on screen. Site it so the screen is not visible from public or
  patient areas, and enforce a short automatic lock.
- **Label waste is PHI on paper** §164.310(d)(2)(i). Misprinted sheets,
  alignment test prints and partly used label sheets carry accession
  identifiers. They go in secure shred, not the recycling bin. Alignment test
  prints on plain paper count.
- **Printer and media disposal** §164.310(d)(2)(i)–(ii). Thermal-transfer
  ribbon carries a readable negative image of everything printed through it —
  treat used ribbon as PHI waste. Many network label printers retain jobs in
  internal storage or on a drive; clear it before the device is serviced,
  returned at end of lease, or disposed of.
- **Specimen storage.** Once labels carry only accession numbers, a freezer
  inventory that maps positions to accession numbers is itself ePHI and needs
  the same protection as the workbook.

---

## 5. Technical safeguards (45 CFR 164.312)

### Access control §164.312(a)

- Store the workbook on a network share or managed folder with permissions
  granted to the specimen-processing role only — not on a personal desktop, not
  in a personal cloud folder, not on a USB stick.
- **Every person needs their own operating-system account.** The add-in records
  `Environ$("USERNAME")` as the operator. Under a shared login, every audit entry
  says the same thing and the audit trail is worthless. This is the single most
  common way audit controls are defeated in small labs.
- Excel's *Application.UserName* is recorded too, but only as a cross-check: any
  user can edit it in Options, so it cannot be relied on for identification.
- Automatic logoff §164.312(a)(2)(iii): enforce screen lock by policy.

### Audit controls §164.312(b)

`src/vba/modAudit.bas` writes an append-only TSV log recording, per event: schema
version, ISO-8601 local timestamp with UTC offset, operating-system account,
Excel display name, machine name, action, label count, the accession identifiers
involved, and free-text detail. Self-test passes and failures are logged, so you
can establish whether the system was known-good when a given batch was printed.

Deploy it properly:

- Set `AuditLogDirectory` (Settings sheet) to a directory where the operator's
  account can **append but not modify or delete**. Leaving it unset writes next
  to the add-in, which is fine for a single-user pilot and not fine for
  production.
- The log contains accession identifiers, so it is ePHI. Protect it accordingly,
  and include it in retention (six years, §164.316(b)(2)(i)).
- Ship it to a central log store or SIEM if you have one. A log that only exists
  on the workstation that wrote it does not survive the incident you will want it
  for.

A label run that cannot be logged is reported as a **failed run**, because an
unlogged print is an unauditable print.

### Integrity §164.312(c) — read this before relying on the hash chain

Each log line carries a CRC32 over its own content chained with the previous
line's value, so editing or deleting a line in the middle breaks the chain
detectably. Verify it from the ribbon: *Audit log status*.

**This is tamper-evident, not tamper-proof.** CRC32 is not a cryptographic hash,
and anyone who can write the file can recompute the entire chain. It defends
against casual editing and accidental truncation, and nothing more. Do not
describe it as a cryptographic seal in your risk analysis. Real integrity
protection is filesystem permissions that allow append but not rewrite, plus
replication to a write-once store.

Data integrity for the *specimen* is handled separately, and is arguably more
important: the ISO/IEC 7064 MOD 37,36 check character appended to each payload
detects every single-character substitution and every transposition of two
adjacent characters. That turns a misread or mistyped identifier into a rejected
scan rather than a silent swap between two real specimens.

### Authentication §164.312(d)

Handled by the operating system. The add-in does not implement its own login,
deliberately: a second, weaker credential store would reduce security, not
increase it.

### Transmission security §164.312(e)

- **Prefer a directly attached label printer** (USB or serial). Then no
  identifier crosses the network to print.
- ZPL sent to a network printer contains the identifier **in clear text**, and
  raw print queues are not encrypted. If a shared printer is unavoidable, treat
  the print path as in-scope: restrict the queue, disable job retention, put the
  printer on a segmented VLAN, and record the residual risk.
- Never email a label sheet or workbook. Never put either in an unmanaged cloud
  sync folder.

### Encryption at rest

Not itself an addressable-implementation checkbox you can skip lightly
(§164.312(a)(2)(iv), §164.312(e)(2)(ii)): if you decide against it you must
document why and what you do instead.

- Enable full-disk encryption on the workstation (BitLocker, FileVault) and on
  any server holding the workbook.
- Excel's own AES-256 workbook password is reasonable defence in depth, but the
  key management is the weak point: a password shared among the bench team is a
  shared credential. Full-disk plus share permissions is the stronger control.
- Note the practical benefit: encryption at rest is what makes a lost laptop a
  documented non-breach under the Breach Notification Rule safe harbour
  (§164.402, and the HHS guidance on secured PHI) rather than a reportable
  breach.

---

## 6. Residual data — the parts people forget

- **No temporary image files.** Symbols are drawn as vector shapes, so no
  rendering of an identifier is ever written to a temp directory. This removes a
  whole category of residual-data problem rather than requiring it to be
  managed.
- **The label output sheet is transient.** It carries identifiers. Remove it
  when printing is done (ribbon → *Remove label sheet*). The workbook and the
  audit log are the records; the label sheet is a print rendering.
- **AutoRecover, versions and backups.** Excel's AutoRecover files, Windows
  Previous Versions, Time Machine and OneDrive version history all retain copies
  of the workbook. They inherit its sensitivity. Make sure the backup path is
  covered by your BAAs and your retention policy.
- **Saved ZPL files.** If you use `SaveZplToFile` while validating a printer,
  those files contain identifiers in clear text. Keep them in the protected
  folder and delete them afterwards.
- **Screenshots and support tickets.** A screenshot of the workbook attached to
  an IT ticket is a disclosure. Train on this.

---

## 7. The overlay HIPAA does not cover: CLIA, CAP and patient safety

HIPAA is about confidentiality. Specimen labelling can also harm patients
directly through misidentification, and that sits under CLIA and, if you are
accredited, CAP checklists. A label system that is perfectly private and
occasionally unreadable — or worse, occasionally wrong — is not acceptable.

The controls in this build that exist for safety rather than privacy:

- **Two identifiers.** CLIA and CAP expect specimens to be traceable to two
  independent identifiers. A tube labelled only with an accession number relies
  on the requisition and the workbook to supply the second. Confirm your
  labelling SOP satisfies your accrediting body — this may mean a second
  identifier on the label, in which case decide deliberately which one, and
  understand you are increasing what the tube discloses.
- **Human-readable text alongside the symbol.** `ShowHumanReadableText` is on by
  default. Keep it on. When a scanner fails — flat battery, frosted label,
  abraded symbol — the only alternative to discarding the specimen is a person
  reading the identifier. A symbol-only label has no degraded mode.
- **The module-size floor.** `MinModuleSizeMm` (default 0.25 mm, about 10 mil)
  makes the add-in refuse to draw a symbol too small to scan reliably. Refusing
  to print is the safe failure; printing an unreadable label is not. See
  `docs/LABEL-GEOMETRY.md`.
- **All-or-nothing runs.** If one row in the selection is invalid, nothing is
  printed. Printing the valid rows and skipping the bad ones shifts every
  subsequent label out of step with the operator's list, and peeling label 7
  onto tube 8 is exactly the mix-up this system exists to prevent.
- **Self-test gating.** Label generation refuses to run until the encoder
  self-test has passed in the current Excel session.
- **Validation before use.** `docs/VALIDATION.md` covers alignment and
  scan-verification with your actual stock, printer and scanner. Changing label
  geometry, printer, label stock or scanner invalidates the previous study.

A note on Excel itself: a spreadsheet is a weak system of record for specimen
tracking — no referential integrity, no concurrent-edit safety, easy silent
corruption by a stray sort. This add-in is a labelling front-end, and it is a
reasonable answer when a LIMS is not available. If you are heading towards
higher volume or regulated reporting, the strategic answer is a LIMS with a
labelling module, and this add-in should be understood as a bridge.

---

## 8. Common mistakes, in the order they usually happen

1. Using an online QR generator or an Office Store add-in — discloses the
   identifier to a third party with no BAA. §2 above.
2. Putting the patient's name or date of birth on the label "so the bench can
   check it" — the tube now discloses PHI to everyone who sees it. Use the
   worksheet for verification instead.
3. Treating the QR symbol as encryption. It is not. §1 above.
4. A shared Windows login for the bench PC — destroys the audit trail.
5. Storing the workbook in a personal OneDrive or Dropbox folder — moves ePHI
   outside your controls and probably outside your BAAs.
6. Printing with "fit to page" or any scaling other than 100% — resizes every
   module and can make an entire sheet unreadable.
7. Recycling misprinted label sheets and alignment test prints instead of
   shredding them.
8. Disabling the self-test or the PHI screen to "save time".
9. Emailing a label sheet to a colleague or to the printer.
10. Never reading the audit log.

---

## 9. Pre-production checklist

Privacy and security:

- [ ] Privacy Officer and Security Officer have reviewed this document.
- [ ] System added to the risk analysis, with decisions and deviations recorded.
- [ ] Label payload confirmed to contain no patient identifiers.
- [ ] Workbook stored on a permission-controlled share; full-disk encryption on.
- [ ] Every operator has an individual OS account; no shared logins.
- [ ] `AuditLogDirectory` set to an append-only location; writability confirmed
      via the ribbon.
- [ ] Audit log included in the six-year retention schedule and in a periodic
      review assigned to a named person.
- [ ] Print path decided and documented (direct-attached preferred; if network,
      retention disabled and residual risk recorded).
- [ ] Label waste and used ribbon routed to secure shred.
- [ ] BAAs in place for IT support and backup vendors.
- [ ] Workforce trained on the payload rule and on stop-on-failure.

Safety and function:

- [ ] Add-in built from source and signed; macro policy set (see
      `docs/DEPLOYMENT.md`).
- [ ] Encoder self-test passes on each bench workstation.
- [ ] `docs/VALIDATION.md` completed with the actual label stock, printer and
      scanner, and signed off.
- [ ] Labelling SOP reviewed against your accrediting body's two-identifier
      expectation.
- [ ] Manual fallback procedure documented for printer or workstation failure.
