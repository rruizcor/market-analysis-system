# Rewear frontend

React + TypeScript + Vite + Tailwind. Talks to the FastAPI backend; the dev
server proxies `/api` and `/health` to `localhost:8000`, so the browser stays on
one origin and there is no CORS preflight.

## Run

```bash
# terminal 1 — the API
cd .. && uvicorn src.main:app --reload

# terminal 2 — the UI
npm install
npm run dev          # http://localhost:5173
```

## Checks

```bash
npm run lint         # tsc --noEmit, strict
npm test             # vitest, pure display + notice logic
npm run verify       # drives a real browser end to end (needs both servers up)
```

`verify.mjs` is the browser verification US-020 requires: it registers a user,
imports a wishlist by paste and by CSV, and asserts that landed cost, savings,
seller trust, the score breakdown, the ranking reasons, skipped lines, and
partial connector failures all render. Screenshots land in `/tmp/rewear-shots`.

To exercise the partial-failure path, start the API with a connector that is
configured but cannot serve results:

```bash
ENABLED_CONNECTORS="mock,seller_offers,poshmark" \
POSHMARK_PARTNER_TOKEN="dummy" uvicorn src.main:app
```

This environment ships a pinned Chromium, so `verify.mjs` launches
`/opt/pw-browsers/chromium` explicitly rather than downloading one. Override
with `CHROMIUM_PATH` elsewhere.

## Layout

```
src/
├── api/client.ts        typed fetch wrapper; ApiError carries the server's detail
├── auth/AuthContext.tsx session state, token in localStorage, verified against /me
├── components/          AuthPanel, ImportPanel, ItemResults, ResultCard, ConnectorNotice
├── format.ts            pure display helpers (money, scores, seller, connector)
└── types.ts             mirrors the backend Pydantic models
```

## Notes

- **Money is never a float.** The API sends minor units; `formatMoney` divides
  only at the point of display.
- **Rankings are explained, not asserted.** Every card shows its match, price,
  and seller sub-scores plus the backend's own `reasons`. A ranking a buyer
  cannot interrogate is one they cannot trust.
- **Partial failure is visible.** A connector that fails is named, with results
  from the surviving sources shown alongside. Failures common to every item are
  hoisted into one notice instead of repeated under each.
- **Known limitation:** the token is kept in `localStorage`, which any script on
  the origin can read. Acceptable while this is a prototype; it should become an
  httpOnly cookie before real accounts exist.
- **Not built yet:** the seller side. Sellers can register and the API serves
  them, but there is no UI for browsing open requests or placing bids.
