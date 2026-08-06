# Label geometry: making the symbol big enough to scan

Small square labels are the hard constraint in this system. A QR symbol that is
a fraction of a millimetre too small does not degrade gracefully — it stops
scanning, and it stops scanning at the bench, with a frozen tube in someone's
hand. This document shows the arithmetic so you can choose label stock and
payload length deliberately rather than discovering the limit in production.

The add-in enforces the conclusion: `modQRRender.PlanQrGeometry` computes the
printed module size and **refuses to draw** below `MinModuleSizeMm`. Refusing to
print is the safe failure.

---

## The four numbers that interact

1. **Payload length** — how many characters go in the symbol.
2. **QR version** — the module grid size. Longer payloads need a bigger grid.
3. **Quiet zone** — four modules of light margin on every side, required by
   ISO/IEC 18004. It is part of the symbol's footprint, not optional padding.
4. **Printed module size** — the physical size of one black or white square.

Total footprint in modules = version modules + 8 (four each side).

| QR version | Symbol modules | With quiet zone | Alphanumeric capacity at ECC Q |
|---|---|---|---|
| 1 | 21 × 21 | 29 × 29 | 16 characters |
| 2 | 25 × 25 | 33 × 33 | 29 characters |
| 3 | 29 × 29 | 37 × 37 | 47 characters |

Note the cliff: going from a 16-character to a 17-character payload moves you
from version 1 to version 2, which adds four modules per side. In a fixed label
area every module then shrinks by about 12%. **Payload length is the main lever
you control.**

This is why `modPayload.PAYLOAD_MAX_LENGTH` is 20 — it keeps every payload
inside version 2 at error-correction level Q.

---

## Module size for a 0.5 inch square label

12.7 mm square, quiet zone 4, the default configuration:

| Layout | Symbol area | Version | Module size | 203 dpi | 300 dpi |
|---|---|---|---|---|---|
| Symbol only | 12.70 mm | v1 | 0.438 mm (17.2 mil) | 3.50 dots | 5.17 dots |
| Symbol only | 12.70 mm | v2 | 0.385 mm (15.2 mil) | 3.08 dots | 4.55 dots |
| With text band | 10.40 mm | v1 | 0.359 mm (14.1 mil) | 2.87 dots | 4.24 dots |
| With text band | 10.40 mm | v2 | 0.315 mm (12.4 mil) | 2.52 dots | 3.72 dots |

The text band is 2.3 mm, which is what a 4.5 pt human-readable line occupies.

All four are above the 0.25 mm (10 mil) floor, so a 0.5 in square label works —
but v2 with a text band at 203 dpi has little margin left. If your accession
numbers are long, either move to a 300 dpi printer or use a larger label.

## Larger labels, for comparison

With a 2.3 mm text band:

| Label | Version | Module size | 203 dpi | 300 dpi |
|---|---|---|---|---|
| 0.75 in (19.1 mm) | v1 | 0.579 mm (22.8 mil) | 4.63 dots | 6.84 dots |
| 0.75 in (19.1 mm) | v2 | 0.509 mm (20.0 mil) | 4.07 dots | 6.01 dots |
| 1.0 in (25.4 mm) | v1 | 0.797 mm (31.4 mil) | 6.37 dots | 9.41 dots |
| 1.0 in (25.4 mm) | v2 | 0.700 mm (27.6 mil) | 5.60 dots | 8.27 dots |

---

## Why 0.25 mm (10 mil) is the floor

`MinModuleSizeMm` defaults to 0.25 mm. This is a practical threshold, not a
figure from the standard:

- Handheld imagers used in labs generally resolve down to about 10 mil (0.25 mm)
  reliably on a good print. Below that, read rates fall off quickly.
- Cryo labels do not stay pristine. They frost, they get handled with gloves,
  they get written on, they get abraded in racks, and they go through
  freeze–thaw. Every one of those effectively reduces the usable module size.
- Thermal printing spreads dots slightly. At small module sizes that spread
  starts to close the gaps between adjacent light modules.

If you have a validated scanner that does better, you may lower the floor — but
you must repeat the study in `docs/VALIDATION.md`, and record the decision in
your risk analysis. Lowering it without re-validating is how a lab ends up with
a drawer of unreadable tubes.

## Why whole dots matter on thermal printers

`modZPL` requires at least **2 dots per module** and rounds the dots per module
*down to a whole number*. A fractional module size makes the printer round some
modules up and others down, so the grid stops being uniform and decoders that
rely on even module spacing start failing.

At 203 dpi (8 dots/mm) with a 10.40 mm symbol area, v2 gives 2.52 dots per
module, which rounds to 2 — the minimum. At 300 dpi the same layout gives 3.72,
rounding to 3, with far more headroom. **For 0.5 in labels with a text band,
prefer a 300 dpi printer.**

---

## Choosing an accession number format

The example format used throughout the code is:

```
26-0001-D1N
│  │    │ └── check character (ISO/IEC 7064 MOD 37,36)
│  │    └──── aliquot: D = DNA, R = RNA, then the aliquot number
│  └───────── sequence within the year
└──────────── two-digit year
```

That is 11 characters, comfortably inside version 1. `26-0001-D125` (a
two-digit aliquot number) is 12 characters and still version 1.

Practical guidance:

- **Stay at or under 16 characters** including the check character, and every
  symbol stays version 1. This is the single most valuable thing you can do for
  scan reliability.
- **Use QR alphanumeric mode's character set** — uppercase `A–Z`, digits, and
  `-` `.` — which the payload validator enforces. Lowercase letters or
  underscores force byte mode, which uses 8 bits per character instead of 5.5,
  and can push you up a version for the same visible length.
- **Do not embed a URL.** `https://lab.example/s/26-0001-D1` is 32 characters and
  needs version 2 or 3 for the same identifier. It also turns any phone that
  scans the tube into a request to your server, which is a disclosure path you
  do not want.
- **Do not encode the collection date.** It lengthens the payload and, under
  §164.514(b)(2)(i)(C), dates more specific than a year are identifiers.

---

## Changing the geometry

Settings live on the `QRLabelConfig` sheet inside the add-in (ribbon →
*Settings*):

| Setting | Meaning |
|---|---|
| `LabelWidthMm`, `LabelHeightMm` | Printable area of one label |
| `LabelsAcross`, `LabelsDown` | Grid on a sheet |
| `MarginLeftMm`, `MarginTopMm` | Paper edge to the first label |
| `GapXMm`, `GapYMm` | Gaps between labels |
| `QuietZoneModules` | Light margin, minimum 4 (values below 4 are clamped) |
| `ErrorCorrectionLevel` | `L`, `M`, `Q` or `H`; `Q` is the default |
| `MinModuleSizeMm` | Refusal threshold, default 0.25 |
| `ZplDotsPerMm` | 8 for 203 dpi, 11.8 for 300 dpi |

Get the geometry from the label manufacturer's datasheet, not by measuring a
sheet with a ruler — a 0.3 mm error in pitch accumulates into a visible drift by
the bottom of the sheet.

**Any change to label geometry, label stock, printer or scanner invalidates the
previous validation.** Re-run `docs/VALIDATION.md`.

## Error-correction level

Level Q (recovers ~25% of the symbol) is the default and is the right choice for
cryo labels, which get physically damaged.

The temptation is to drop to level L (~7%) because it fits more characters in a
smaller version. Resist it: the extra capacity buys you a slightly smaller
symbol, and costs you the damage tolerance that matters when a label has been in
a −80 °C freezer for two years. If you need more capacity, shorten the
identifier instead.
