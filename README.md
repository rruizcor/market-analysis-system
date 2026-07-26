# Rewear

A sourcing agent for secondhand clothing. Buyers hand over a wishlist; the agent
searches resale marketplaces for the same or comparable items and returns the
cheapest trustworthy way to buy each one. Human resellers can then bid against
those results through the same ranking pipeline.

## How it works

```
wishlist (paste / CSV / public Amazon URL)
    -> normalize into canonical items   (brand, size, color, category, budget)
    -> fan out across connectors        (concurrent, per-connector timeout)
    -> deduplicate
    -> match and filter                 (size/brand/condition/budget)
    -> rank                             (match + landed cost + seller trust)
    -> best buy options
```

Seller bids enter at the connector step rather than being merged in afterward:
a `SellerOffer` renders as a plain `Listing`, so a reseller who beats the market
surfaces above crawled inventory automatically.

### What "best" means

Ranking blends three signals, weighted via `RANK_WEIGHT_*`:

| Signal | Detail |
|---|---|
| **Match** | Weighted attribute score. A confirmed size mismatch is near-fatal; a brand mismatch is only a haircut, so "or something similar" still surfaces. |
| **Price** | `cheapest / landed_cost`, where landed cost = price + shipping + tax. A ratio, not a min-max normalization, so a small price gap doesn't outweigh a much better match. |
| **Seller** | Rating blended with sales volume. Unrated sellers sit at a neutral 0.5 rather than at zero. |

Every result carries `reasons`, so a ranking is explainable rather than a
black box.

## Quick start

```bash
cp .env.example .env
python -m venv venv && source venv/bin/activate
pip install -e ".[dev]"
uvicorn src.main:app --reload
```

No API keys or database are needed to run the default pipeline — the `mock`
connector ships with a fixture catalog.

Source a wishlist end to end:

```bash
curl -X POST localhost:8000/api/sourcing/from-wishlist \
  -H 'content-type: application/json' \
  -d '{
        "source": "manual",
        "text": "Lululemon Align leggings, size 6, black, under $60",
        "connectors": ["mock"],
        "limit": 3
      }'
```

```
0.858  $50.00  Lululemon Align Leggings Black size 6 gently used
       best overall of 2 candidates | brand matches (lululemon) | size 6 available
0.804  $39.97  Athleta Salutation Stash Pocket Leggings Black Size 6
       size 6 available | lowest landed cost (USD 39.97)
```

The exact match wins on fit; the cheaper alternative still appears, because
buyers asked for "these *or similar*".

## API

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health` | Readiness plus which connectors can actually run |
| `GET` | `/api/connectors` | Every connector and whether its credentials are present |
| `POST` | `/api/wishlist/import` | Import and normalize a wishlist |
| `POST` | `/api/sourcing/search` | Source canonical items and/or free-text queries |
| `POST` | `/api/sourcing/from-wishlist` | Import + source in one call |
| `POST` | `/api/requests` | Broadcast a buyer want for resellers to bid on |
| `GET` | `/api/requests` | Open requests (the seller's feed) |
| `POST` | `/api/requests/{id}/offers` | Submit a reseller bid |
| `POST` | `/api/offers/{id}/accept` | Accept a bid |

Interactive docs at `/docs` when the server is running.

## Connectors

| Connector | Status | Notes |
|---|---|---|
| `mock` | Ready | Fixture catalog. Reference implementation and test substrate. |
| `seller_offers` | Ready | Human reseller bids, ranked beside crawled listings. |
| `ebay` | Ready, needs credentials | Live Browse API with OAuth2 client-credentials and token caching. |
| `poshmark` | Gated | No public search API. Awaits partner access — see below. |
| `mercari` | Gated | Same. |

Poshmark and Mercari publish no search API, and scraping them violates their
terms of service. Those connectors are real adapters deliberately gated behind
partner credentials: unblocking them is a business step, not a code step. The
registry skips any unconfigured connector with a warning, so a missing
credential shrinks the result set instead of breaking sourcing.

## Wishlist import

Four sources, none of which touch a buyer's credentials:

- **Paste** — one item per line: `Lululemon Align leggings, size 6, black, under $60`
- **Marketplace links** — paste a Poshmark, Depop, Vinted, or eBay listing URL
- **CSV** — most stores export one; common header spellings are accepted
- **Public Amazon URL** — a list the buyer has deliberately made public

Reading live carts or signed-in sessions is intentionally out of scope; see
AGENTS.md for the reasoning.

### Pasting marketplace links

Neither Poshmark nor Mercari offers a likes/cart export, so the practical way in
is the link a buyer already has open. Most resale platforms put the product name
straight into the URL:

```
poshmark.com/listing/Lululemon-Align-Leggings-Black-Size-6-<id>
                     ^------------- the title is right here -------^
```

That title is recovered by **string parsing alone** — no HTTP request is made,
nothing is crawled, and no platform's terms of service are implicated. The
recovered title then flows through the same parser as typed text, so a bare link
yields brand, size, color, and category.

Buyers can append their own constraints, and both are used:

```
https://poshmark.com/listing/Lululemon-Align-Leggings-Black-Size-6-<id> under $60
https://www.vinted.com/items/987654321-dr-martens-1460-boots-black size 8
```

Extraction is generic rather than a per-platform regex, so a marketplace we have
never seen still works if its URLs are shaped the same way. Mercari uses opaque
ids (`/us/item/m12345678`) that carry no product name; such a link is reported
in `skipped` rather than imported as a nonsense item, unless the buyer typed
something alongside it.

## Persistence

Buyer requests and seller offers live behind one async `OfferRepository`
interface with two implementations, selected by the `PERSISTENCE` setting:

| `PERSISTENCE` | Backend | Notes |
|---|---|---|
| `memory` (default) | Process-local dict | No database needed. **Resets on restart.** |
| `database` | PostgreSQL via SQLAlchemy async | Durable. Run migrations first. |

```bash
docker-compose up -d db
alembic upgrade head
PERSISTENCE=database uvicorn src.main:app --reload
```

The same contract test suite runs against both implementations, so swapping
backends cannot change behavior. A separate test asserts the Alembic migration
produces exactly the schema the ORM models declare, so the two cannot drift.

Nothing downstream — routes, the seller-offer connector, the sourcing pipeline —
knows which backend is in use.

## Development

```bash
pytest              # 290 tests
mypy src config     # strict
ruff check src config tests
```

## Project structure

```
src/
├── models/        Domain: Money, Condition, Listing, CanonicalItem, offers
├── matching/      Normalization, vocab, similarity, the matcher
├── ranking/       Rank scoring
├── connectors/    Connector contract, registry, mock/eBay/partner/seller-offer
├── wishlist/      Paste, CSV, and public Amazon import
├── services/      Sourcing pipeline, offer repositories
├── database/      ORM models, session factory, domain mappers
└── api/           Routes, schemas, dependency wiring
alembic/           Migrations
config/settings.py All configuration from environment variables
prd.json           Roadmap as user stories (Ralph loop format)
```

## Roadmap

`prd.json` tracks the full backlog. The sourcing pipeline, connector layer,
wishlist import, HTTP API, the seller bidding layer, and persistence are
implemented. The main gaps before this is a product: authentication, payments
and escrow, a frontend, and live marketplace coverage beyond eBay.

## License

MIT
