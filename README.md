# Rewear

A sourcing agent for secondhand clothing. Buyers hand over a wishlist; the agent
searches resale marketplaces for the same or comparable items and returns the
cheapest trustworthy way to buy each one. Human resellers can then bid against
those results through the same ranking pipeline.

## How it works

```
wishlist (paste / marketplace links / CSV / public Amazon URL)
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

Register, then source a wishlist end to end:

```bash
TOKEN=$(curl -s -X POST localhost:8000/api/auth/register \
  -H 'content-type: application/json' \
  -d '{"email":"you@example.com","password":"a good long password",
       "display_name":"You","roles":["buyer"]}' | jq -r .access_token)

curl -X POST localhost:8000/api/sourcing/from-wishlist \
  -H 'content-type: application/json' \
  -H "Authorization: Bearer $TOKEN" \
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

| Method | Path | Auth | Purpose |
|---|---|---|---|
| `GET` | `/health` | — | Readiness plus which connectors can actually run |
| `GET` | `/api/connectors` | — | Every connector and whether its credentials are present |
| `POST` | `/api/auth/register` | — | Create an account, returns a token |
| `POST` | `/api/auth/login` | — | Exchange credentials for a token |
| `GET` | `/api/auth/me` | any | The authenticated caller |
| `POST` | `/api/wishlist/import` | any | Import and normalize a wishlist |
| `POST` | `/api/sourcing/search` | any | Source canonical items and/or free-text queries |
| `POST` | `/api/sourcing/from-wishlist` | any | Import + source in one call |
| `POST` | `/api/requests` | buyer | Broadcast a want for resellers to bid on |
| `GET` | `/api/requests` | any | Sellers get the open feed; buyers get their own |
| `GET` | `/api/requests/{id}` | any | Buyer sees all bids; seller sees only their own |
| `POST` | `/api/requests/{id}/offers` | seller | Submit a bid |
| `GET` | `/api/offers/mine` | seller | Every bid you have placed, with its outcome |
| `POST` | `/api/offers/{id}/accept` | buyer | Accept a bid on your own request |
| `POST` | `/api/offers/{id}/decline` | buyer | Decline a bid on your own request |
| `POST` | `/api/offers/{id}/withdraw` | seller | Withdraw your own bid |
| `POST` | `/api/orders` | buyer | Buy an accepted bid; captures into escrow |
| `GET` | `/api/orders` | any | Orders you are a party to |
| `POST` | `/api/orders/{id}/ship` | seller | Mark shipped; starts the release clock |
| `POST` | `/api/orders/{id}/confirm` | buyer | Confirm delivery; settles the order |
| `POST` | `/api/orders/{id}/dispute` | buyer | Raise a claim; freezes settlement |
| `GET` | `/api/orders/{id}/ledger` | party | The audit trail and account balances |

Interactive docs at `/docs` when the server is running.

## Authentication

Bearer JWTs. Register or log in, then send `Authorization: Bearer <token>`.

```bash
TOKEN=$(curl -s -X POST localhost:8000/api/auth/register \
  -H 'content-type: application/json' \
  -d '{"email":"you@example.com","password":"a good long password",
       "display_name":"You","roles":["buyer","seller"]}' | jq -r .access_token)
```

A user can hold both roles — reselling and buying are the same people in
secondhand clothing.

Identity always comes from the token, never from the request body. A buyer
cannot post a request as someone else, and a seller cannot supply their own
`rating` or `sales_count` — those are ranking inputs, so they have to be earned
from completed sales rather than self-declared.

Ownership rules follow the domain rather than the roles: the buyer who posted a
request accepts or declines its bids, and the seller who made a bid withdraws
it. A request belonging to someone else returns **404, not 403**, so the API
does not confirm an id exists to people who cannot see it.

Passwords are bcrypt-hashed after a SHA-256 pre-hash — bcrypt ignores bytes
past 72, so without it two long passphrases sharing a prefix would open the
same account.

In production (`APP_ENV=production`) the app refuses to start with a default or
short signing key, or with `PERSISTENCE=memory`.

## Payments and escrow

> **This has never moved real money.** The default provider is a simulator. A
> Stripe adapter exists but has never run against Stripe — see the warning in
> `src/payments/stripe_provider.py` and US-033 before enabling it. There is
> also a **money transmitter licensing question**: holding buyer funds on your
> own balance is regulated in most US states, which is what Stripe Connect
> exists to avoid. That needs legal review, not a code review.

Money moves in one shape: capture into escrow, hold, then either settle or
refund.

```
checkout ──capture──▶ HELD ──ship──▶ SHIPPED ──confirm──▶ DELIVERED ──▶ RELEASED
                       │              │                                  ▲
                       │              └──────── auto-release ────────────┘
                       └──▶ DISPUTED ──▶ REFUNDED | RELEASED
```

Three rules the tests hold it to:

| Rule | Why |
|---|---|
| **The fee split reconstructs the total, to the cent** | Computing fee and payout independently loses or invents money when rounding falls badly. The fee is rounded once; the payout is the remainder. |
| **Escrow nets to zero on every terminal order** | Derived by replaying the ledger, not stored. If it is non-zero, money went missing. |
| **Every transaction balances** | Debits equal credits, enforced in the model — an unbalanced transaction cannot be constructed, let alone posted. |

Every provider call carries an idempotency key derived from the order, so a
checkout retried after a timeout collapses onto the original charge instead of
billing twice. A shipped order settles on its own after
`ESCROW_AUTO_RELEASE_DAYS`, so a buyer who stops responding cannot withhold a
seller's money indefinitely.

The ledger is append-only. Correcting it means posting a reversing transaction,
never editing history.

```
$ curl .../api/orders/<id>/ledger
capture          escrow    debit  $ 34.00
capture          buyer     credit $ 34.00
release_fee      platform  debit  $  2.89
release_payout   seller    debit  $ 31.11
release_payout   escrow    credit $ 34.00
balances: buyer -$34.00 | escrow $0.00 | platform $2.89 | seller $31.11
```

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

## Frontend

A React + TypeScript + Vite buyer interface lives in `frontend/`.

```bash
uvicorn src.main:app --reload      # terminal 1
cd frontend && npm install && npm run dev   # terminal 2 -> localhost:5173
```

It covers registration, all four import paths, and a results view that shows
each option's landed cost, savings, seller trust, and — visibly, not tucked
away — the match/price/seller sub-scores and the backend's own ranking reasons.
Connector failures are named while surviving sources still render.

The seller desk covers the other side: browse open buyer requests, see how much
competition each has, bid with a live view of what the buyer would pay all-in,
and track outcomes. A user holding both roles gets a Buy/Sell switch.

`npm run verify` and `npm run verify:seller` drive a real Chromium through both
flows. See `frontend/README.md`.

## Development

```bash
pytest              # 508 tests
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
├── auth/          Passwords, tokens, and the role dependencies
├── payments/      Provider interface, simulator, Stripe adapter, fee split
├── services/      Sourcing pipeline, offer and user repositories
├── database/      ORM models, session factory, domain mappers
└── api/           Routes, schemas, dependency wiring
alembic/           Migrations
frontend/          React + TypeScript buyer interface
config/settings.py All configuration from environment variables
prd.json           Roadmap as user stories (Ralph loop format)
```

## Roadmap

`prd.json` tracks the full backlog. The sourcing pipeline, connector layer,
the seller bidding layer, persistence, and authentication are implemented. The
main gaps before this is a product: a verified payment provider (US-033),
a checkout UI, seller inventory sync, and live marketplace coverage beyond eBay.

## License

MIT
