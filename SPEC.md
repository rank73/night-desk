# Night Desk — eBay.co.uk Auction Hunter

Local web app for spotting under-watched eBay UK auctions: ending soon, few/no bids, finishing at odd UK hours, or titled with search-killing spelling mistakes.

## Constraints

- Marketplace: **ebay.co.uk** (`EBAY_GB`) only.
- Listing type: **auctions** (`buyingOptions:{AUCTION}`).
- Official **Browse API** only (Finding API is decommissioned). Demo mode must work with no credentials.
- No scraping of ebay.co.uk HTML. No bidding/sniping automation — this is a research desk, not a bidder.

## Stack

- Python 3.11+, FastAPI, uvicorn
- stdlib + `httpx` for eBay
- Vanilla HTML/CSS/JS (no React/build step)
- pytest for tests
- Local JSON watchlist (`data/watchlist.json`)

## Layout

```
ebay-uk-hunter/
  README.md
  requirements.txt
  .env.example
  SPEC.md
  app/
    __init__.py
    main.py            # FastAPI app, static mount, API routes
    models.py          # dataclasses / pydantic models
    ebay_client.py     # OAuth + Browse search
    signals.py         # off-hours + typo + score
    demo_data.py       # realistic UK demo auctions
    watchlist.py       # JSON file persistence
    categories.py      # load static UK tree
    static/
      index.html
      styles.css
      app.js
    data/
      categories_gb.json
      brands.json
  tests/
    test_signals.py
    test_api.py
    test_ebay_client.py
    conftest.py
```

## API contract

All JSON. Times in ISO-8601. Money as `{value: number, currency: "GBP"}`.

### `GET /api/status`

```json
{
  "app": "night-desk",
  "marketplace": "EBAY_GB",
  "mode": "demo" | "live",
  "has_credentials": false,
  "uk_now": "2026-09-10T23:14:00+01:00"
}
```

`mode` is `live` only when `EBAY_CLIENT_ID` and `EBAY_CLIENT_SECRET` are set **and** `?source=live` is used (or default-to-live when creds exist). Always allow `?source=demo` to force fixtures.

### `GET /api/categories?q=`

Returns `{ "categories": [ { "id": "1249", "name": "Video Games & Consoles", "children": [ ... ] } ] }`
Optional `q` filters by name (case-insensitive). Include a flattened `leaves` list of searchable categories.

### `GET /api/search`

Query params:

| param | default | notes |
|---|---|---|
| category_id | (none) | eBay category id; required unless `q` set |
| q | "" | keyword |
| hours | 6 | end within N hours (1–72) |
| max_bids | 1 | 0 = none, 1–20 = few |
| min_price | | GBP |
| max_price | | GBP |
| limit | 50 | 1–200 |
| source | auto | `demo` \| `live` \| `auto` |
| sort | bargain | `bargain` \| `ending` \| `bids` \| `price` |

Response:

```json
{
  "source": "demo",
  "query": { "category_id": "1249", "hours": 6, "max_bids": 1 },
  "total": 12,
  "highlights": { "off_hours": 4, "typos": 3, "zero_bids": 7, "ending_soon": 2 },
  "items": [ Item ]
}
```

### Item shape

```json
{
  "item_id": "v1|123|0",
  "legacy_id": "123",
  "title": "Nikie Air Max 90 size 9",
  "url": "https://www.ebay.co.uk/itm/123",
  "image": "https://...",
  "current_price": { "value": 12.5, "currency": "GBP" },
  "shipping": { "value": 3.99, "currency": "GBP" } | null,
  "bid_count": 0,
  "condition": "Used",
  "location": "Manchester, United Kingdom",
  "end_time_utc": "2026-09-11T02:14:00Z",
  "end_time_uk": "2026-09-11T03:14:00+01:00",
  "uk_hour": 3,
  "uk_weekday": "Fri",
  "seconds_remaining": 5400,
  "buying_options": ["AUCTION"],
  "signals": {
    "off_hours": { "flag": true, "severity": "high", "score": 28, "reason": "Ends 03:14 UK on a weekday — most bidders are asleep" },
    "typo": { "flag": true, "severity": "high", "score": 22, "matches": [{"token": "Nikie", "suggestion": "Nike", "distance": 1}] },
    "low_bids": { "flag": true, "severity": "high", "score": 20, "reason": "0 bids" },
    "ending_soon": { "flag": true, "severity": "medium", "score": 12, "reason": "Ends in 1h 30m" },
    "bargain_score": 82
  }
}
```

`bargain_score` is 0–100, sum of component scores, capped.

### Watchlist

- `GET /api/watchlist` → `{items: [...ids plus snapshot]}`
- `POST /api/watchlist` body `{item_id, title, url, notes?}`
- `DELETE /api/watchlist/{item_id}`

## eBay Browse client

- Token: `POST https://api.ebay.com/identity/v1/oauth2/token` client_credentials, scope `https://api.ebay.com/oauth/api_scope`
- Cache token until ~60s before expiry
- Search: `GET https://api.ebay.com/buy/browse/v1/item_summary/search`
- Headers: `Authorization: Bearer`, `X-EBAY-C-MARKETPLACE-ID: EBAY_GB`
- Query: `category_ids`, `q`, `sort=endingSoonest`, `limit`, `offset`
- Filter string (comma-separated, not URL-encoded until request):
  `buyingOptions:{AUCTION},bidCount:[..MAX],itemEndDate:[NOW..NOW+hours],priceCurrency:GBP`
  Optional `price:[min..max]`
- Map `itemSummaries[]` → Item (without signals). Signals applied in one place after fetch.
- On API error, raise a typed error; the route returns 502 with message. Demo mode never calls eBay.

## Signals

### Off-hours (Europe/London, handles BST)

Severity:

- **high**: UK local hour 00–05 inclusive
- **medium**: 06–07 or 22–23
- **low**: Sunday before 10:00 or weekday before 09:00 (if not already higher)

Score: high 28, medium 16, low 8. `flag` true if score > 0.

### Typos / search-killing titles

- Load `app/data/brands.json`: `{ "brands": [ {"name": "Nike", "aliases": ["nike"], "min_len": 4 } ], "common_words": ["with","and",...] }`
- Tokenise title: split on whitespace/punctuation, keep tokens length ≥ 4
- Skip tokens that are purely numeric, model-like (`[A-Z]{0,3}\d{2,}`), or in `common_words`
- Exact brand match → not a typo
- Else Levenshtein to each brand/alias:
  - distance 1 and brand len ≥ 4 → high
  - distance 2 and brand len ≥ 6 → medium
- Also flag concatenated misses: title contains a brand with one insertion/deletion as a substring (e.g. `playstatoin`)
- Do not flag UK vs US spelling (`colour`/`color`) — keep a small ignore list
- `cannon` vs `Canon`: flag only if another camera-ish token present OR category is cameras; otherwise skip (cannon is an English word). Put `"cannon"` in a `ambiguous` list on the Canon brand.

Score: high 22, medium 12, plus 4 per extra match, cap 30.

### Low bids

- 0 bids → high, score 20
- 1 bid → medium, score 10
- else if ≤ max_bids filter → low, score 4

### Ending soon

- ≤ 15 min → high 18
- ≤ 60 min → medium 12
- ≤ 3 h → low 6

`bargain_score` = min(100, sum of the four scores).

## Demo data

At least 16 items covering:

- 0-bid off-hours typo (should rank top)
- 0-bid daytime clean title
- High-bid item (should be filterable out)
- Ending in < 15 min
- Camera “Cannon EOS”
- “Playstatoin 5”
- “Samung Galaxy”
- “Xbos Series X”
- “Addidas gazelle”
- “Rolex” spelled correctly, 8 bids, daytime (low score)
- Sunday 04:00 end
- Weekday 23:30 end
- Item with shipping null
- Missing image
- Price £0.99 no bids
- Long title with punctuation

Use Europe/London-relative times generated at request time (not frozen clock in demo_data — accept `now` datetime).

## UI

Single page “Night Desk”. Dark navy desk, amber for off-hours, magenta for typos, mint for zero bids. UK clock in header.

- Left: category tree (searchable), hours slider, max bids, price, keyword, Hunt button, source badge (demo/live)
- Main: result cards with image, title (typo tokens highlighted), price, bids, UK end time, countdown, signal badges, bargain score bar, eBay link, pin-to-watchlist
- Toolbar: sort, highlight filters (only off-hours / only typos / only zero bids), auto-refresh 60s toggle
- Empty/error/loading states
- Settings: paste client id/secret is **not** in the UI — credentials via `.env` only. Show a setup hint when mode is demo because creds missing.

No login. Local only.

## Tests (must pass without network / eBay keys)

- signals: off-hours BST and GMT cases, typo Nike/Nikie, Playstatoin, ignore colour, cannon without camera context, score cap
- demo search returns items, respects max_bids and hours
- API `/api/status`, `/api/categories`, `/api/search?source=demo`
- watchlist round-trip
- ebay_client filter builder unit tests (no HTTP)

## Run

```
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # optional live keys
uvicorn app.main:app --reload --host 127.0.0.1 --port 8787
```

Open http://127.0.0.1:8787
