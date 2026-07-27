# Agent Instructions for Rewear

Instructions for AI agents (including Ralph) working on this codebase.

## Critical Security Rules

### API Keys and Secrets

**NEVER hardcode API keys, passwords, or secrets in any file.**

1. **Environment variables only**: all configuration loads from `config/settings.py`

   ```python
   from config.settings import get_settings

   settings = get_settings()
   client_id = settings.ebay_client_id  # from EBAY_CLIENT_ID
   ```

2. **Never commit**: `.env` files, real key values, credentials, tokens, `*.pem`, `*.key`

3. **Tests must not need real keys.** Connectors take credentials via constructor
   arguments and an injectable `httpx.AsyncClient`, so tests use
   `httpx.MockTransport` — see `tests/unit/test_connectors.py`.

## Scope Boundaries (read before adding a data source)

These are product decisions with legal weight. Do not quietly widen them.

### Wishlist and cart access

Supported: **public Amazon wishlist URLs, pasted text, pasted marketplace
listing links, and CSV upload.**

Do **not** add: live cart reading, signed-in session capture, credential
storage, or a browser extension that acts as the buyer. Those put us in custody
of retail credentials and run against most retailers' terms of service. The
product works without them.

**Listing links are parsed, never fetched.** `src/wishlist/listing_urls.py`
recovers a product title from a URL's slug using string operations only. Do not
"improve" it by fetching the page to read the title — that converts a
zero-request feature into scraping, which is exactly what the connector layer is
gated against. Poshmark returns 403 to automated fetches anyway.

Title extraction is deliberately generic (slug heuristic + id stripping) rather
than a regex per marketplace. Per-platform patterns break whenever a platform
changes its URLs; the heuristic degrades to "no title", and the caller falls
back to whatever the buyer typed. `_PLATFORMS` is for labeling only — never gate
parsing on it.

`validate_wishlist_url` is also an SSRF guard — the URL is user-supplied and
fetched server-side. Keep the host and scheme allowlists intact.

### Marketplace connectors

Poshmark and Mercari have **no public search API**, and scraping them violates
their terms of service. `src/connectors/resale_partners.py` gates them behind
partner credentials on purpose. Do not "fix" them by adding a scraper. eBay is
the reference live connector because its Browse API is public and documented.

## Project Patterns

### Adding a connector

1. Subclass `MarketplaceConnector` (`src/connectors/base.py`); set `name` and
   `display_name` as `ClassVar`s.
2. Implement `async def search(self, query: SearchQuery) -> list[Listing]`.
   Return `[]` for no results — never raise for an empty result set.
3. Raise `ConnectorError` subclasses for genuine failures. The sourcing service
   isolates them per-connector and reports them in `connector_errors`.
4. If it needs credentials, set `requires_credentials = True` and implement
   `is_configured()`. The registry skips unconfigured connectors with a warning.
5. Accept an optional `httpx.AsyncClient` so tests can inject a mock transport,
   and release it in `aclose()`.
6. Register it in `build_default_registry` (`src/connectors/registry.py`).

Anything satisfying this interface ranks alongside everything else — that is how
human seller offers compete with crawled inventory
(`src/connectors/seller_offers.py`).

### Money

Always `src.models.common.Money`, never floats. It stores minor units and
refuses cross-currency arithmetic. Build with `Money.from_dollars(...)`.
Compare on **landed cost** (price + shipping + tax), not sticker price — that is
what the buyer actually pays, and budget filtering depends on it.

### Matching

- Normalization lives in `src/matching/normalize.py` and must stay pure and
  deterministic; matching quality is only debuggable if normalization is.
- Vocabularies (brands, sizes, colors, categories, condition phrases) live in
  `src/matching/vocab.py`. Growing them is a data change, not a code change.
- Scoring rules: only *applicable* signals count toward the weighted average; an
  attribute the buyer never specified is not scored. An attribute the buyer
  wants but the listing omits scores a neutral 0.5 — **unstated is uncertain,
  not wrong**. Only confirmed contradictions trigger the multiplicative gates.

### Ranking

Price scoring is a **ratio** (`cheapest / cost`), not min-max normalization.
This was a real bug: min-max forces the priciest candidate to exactly 0.0, so
with few candidates a $10 gap swung the price term across its whole range and
an off-brand item beat an exact match. See
`test_exact_match_beats_a_slightly_cheaper_near_miss`. Do not revert to min-max.

### Authentication

- Identity **always** comes from the access token. Never accept a user id,
  buyer id, or `SellerRef` from a request body — those were real spoofing holes,
  and a client-supplied seller rating feeds the ranking directly.
- A seller's `rating` and `sales_count` stay unset at bid time. They are earned
  from completed sales; `trust_score` scores an unrated seller at a neutral 0.5.
- `get_current_user` decodes the token **and loads the user**. Trusting claims
  alone would keep a deleted or disabled account working until token expiry.
- Ownership follows the domain, not the role name: the buyer who posted a
  request accepts/declines its bids; the seller who made a bid withdraws it.
- Return **404, not 403**, for a record the caller may not see. A 403 confirms
  the id exists.
- Passwords are SHA-256'd before bcrypt. bcrypt silently ignores bytes past 72,
  so without it two long passphrases sharing a prefix authenticate each other.
- Use `bcrypt` and `PyJWT` directly. Do **not** reintroduce passlib (breaks on
  bcrypt 5.x, imports `crypt` which Python 3.13 removed) or python-jose
  (unmaintained).
- Token algorithms are pinned on decode. Accepting the token's own `alg` would
  let an attacker present `alg: none`.
- New protected endpoint? Add it to `TestAuthorization.PROTECTED` so the
  parametrized test proves it rejects anonymous callers.

### Seller side

- A seller may hold only **one live bid per request**. Stacking bids would let
  one seller crowd out rivals; withdrawing frees them to rebid.
- **Nobody bids on their own request**, including dual-role users. Rejected
  server-side, and `RequestView.is_mine` lets the UI hide it rather than offer
  a dead end.
- `RequestView` deliberately omits `buyer_id`. Sellers have no need for it, and
  including it would let them correlate separate requests back to one shopper.
  Never add it back — use `is_mine` for the "did I post this" question.
- Bid counts and the caller's own bid come from `offer_counts` and
  `offers_by_seller` — two queries for the whole feed. Do not add a per-request
  lookup; the feed is the busiest screen in the app.
- `offers_by_seller` returns **every** status. A seller needs the outcome of a
  bid, not only whether it is still live.

### Payments and escrow

**Read `src/payments/stripe_provider.py`'s docstring before touching this.**
Nothing here has moved real money, and the Stripe adapter is unverified.

- **The fee split must reconstruct the total exactly.** `split_fee` rounds the
  fee once and takes the payout as the remainder. Never compute both
  independently (8% and 92%) — rounding will lose or invent cents, and it
  surfaces later as a ledger that will not balance.
- **The ledger is append-only.** There is no update or delete on
  `OrderRepository`, deliberately. Correct a mistake by posting a reversing
  transaction.
- **`LedgerTransaction` refuses to be unbalanced.** Debits must equal credits
  and currencies must match. Do not relax that validator to make a test pass.
- **Balances are derived, never stored.** `balance_of` replays entries. A
  stored balance can drift from its entries; a derived one cannot.
- **The fee is frozen onto the order at capture.** Changing
  `PLATFORM_FEE_BASIS_POINTS` must not rewrite what a seller is owed for a sale
  that already happened.
- **Every provider call takes an idempotency key derived from the order id.**
  A retry after a timeout must collapse onto the original charge. Generating a
  fresh key per attempt defeats the entire mechanism.
- **Write the ledger only after the provider confirms.** An entry for money
  that never moved is worse than a missing one: silently wrong beats visibly
  incomplete.
- Order transitions live in `_ALLOWED` in `src/models/orders.py` and nowhere
  else. Add a state there or it is unreachable — which is the point.
- Refunds are an operator action, not a buyer's. A buyer able to refund
  themselves after delivery takes the goods for free.

### Persistence

- `OfferRepository` is **async**. Never add a sync method: a blocking database
  call inside an async handler stalls the event loop.
- Two implementations, chosen by `PERSISTENCE` (`memory` | `database`). Any new
  method must be implemented on **both**, and covered by the shared contract
  suite in `tests/unit/test_offers.py`, which runs every case against each.
- Domain models never import SQLAlchemy; ORM rows never import Pydantic. All
  translation lives in `src/database/mappers.py`.
- `CanonicalItem` is normalized into columns, not stored as JSON, because
  seller-side matching needs to query requests by brand, category, and size.
- Enums are stored as strings holding the enum's value. A native database enum
  needs a migration for every new grade or status; a string column does not.
- Money is stored as integer minor units plus a currency code. No floats.
- **SQLite drops timezone information** even on `DateTime(timezone=True)`.
  `mappers._aware` re-attaches UTC on read — without it, comparing a stored
  timestamp against `datetime.now(UTC)` raises. Expiry is therefore filtered in
  Python; status is filtered in SQL so loaded rows stay bounded.
- Adding a query? Prefer a purpose-built repository method over fetching
  everything and filtering in Python. `live_offers_for_item` exists because the
  connector's previous fetch-all-then-look-up-each-request was an N+1.
- Schema changes need an Alembic migration. `test_migration_matches_the_orm_models`
  fails if the migration and the models drift apart.

### API

- FastAPI with Pydantic models, async handlers.
- Request/response bodies in `src/api/schemas.py`; domain models in `src/models/`.
- Dependency wiring in `src/api/deps.py`. The offer repository is a process
  singleton — swap `get_offer_repository` for a database implementation.
- Map `WishlistImportError` to 400, unknown ids to 404.

### Frontend (`frontend/`)

- Types in `src/types.ts` mirror the backend Pydantic models. Change a response
  model and you must change both.
- Money arrives as minor units. Divide only in `formatMoney`, at display time —
  never store or compute on a float.
- Ranking explanations are part of the product, not debug output. Every result
  card shows the match/price/seller sub-scores and the backend's `reasons`.
- Connector failures must stay visible. `sharedConnectorErrors` hoists failures
  common to every item into one notice; per-item notices show only what is
  unique to that item.
- New interactive element? Give it a `data-testid` and assert it in
  `verify.mjs` — that script is US-020's definition of done.
- The dev server proxies `/api` and `/health` to :8000, so the client uses
  relative paths only. Do not hardcode an API origin.
- Chromium is pinned in this environment; `verify.mjs` launches
  `/opt/pw-browsers/chromium` rather than downloading. Never run
  `npx playwright install`.

### Testing

- `asyncio_mode = "auto"`, so async tests need no decorator.
- Shared fixtures and the `make_listing` helper are in `tests/conftest.py`.
- Test behavior, not implementation. Each test's name should state the rule it
  protects; add a docstring when the *why* is not obvious from the name.

## File Locations

| Component | Location |
|---|---|
| Settings | `config/settings.py` |
| Domain models | `src/models/` |
| Matching + vocab | `src/matching/` |
| Ranking | `src/ranking/ranker.py` |
| Connectors | `src/connectors/` |
| Wishlist import | `src/wishlist/` |
| Sourcing pipeline | `src/services/sourcing.py` |
| API routes | `src/api/routes/` |
| Tests | `tests/unit/`, `tests/integration/` |

## Common Gotchas

1. **In-memory is still the default.** `PERSISTENCE=memory` does not survive a
   restart. Call `reset_dependencies()` between tests that touch it, and set
   `PERSISTENCE=database` (plus `alembic upgrade head`) for anything durable.
2. **`Money` is frozen.** Use `model_copy(update=...)`, and never construct a
   negative amount — subtraction clamps at zero.
3. **The mock connector caches its catalog** via `lru_cache` keyed on the
   fixture path. Pass a distinct path in tests that need a different catalog.
4. **Budget filters on landed cost**, so a `$58` item with `$7.97` shipping is
   correctly excluded by an "under $60" budget.
5. **Connector timeouts are per-connector**, not per-request; a hung
   marketplace degrades results rather than failing the call.
6. **`mypy` runs strict.** New code needs full annotations.

## Quality Gates

```bash
pytest
mypy src config
ruff check src config tests alembic
```

All three must pass before committing.
