# Night Desk

A local web desk for **ebay.co.uk auctions** that are close to ending with few or no bids. It highlights two kinds of listings other buyers often miss:

- **Off-hours endings** — 00:00–07:00 and late-night UK time, when most bidders are asleep
- **Search-killing typos** — titles like “Nikie”, “Playstatoin”, “Samung” that never show up in a normal search

Those are the lots you can often buy cheap and resell later. This app does **not** bid for you. It is a research board.

## Features

- Selectable UK category tree
- Filters: ending within N hours, max bids, price, keyword
- Bargain score combining time-left, bid count, odd hours, and spelling mistakes
- Demo mode with realistic fixtures (no eBay keys required)
- Live mode via the official **eBay Browse API** (Finding API is retired)
- Local watchlist

## Setup

```bash
git clone https://github.com/rank73/night-desk.git
cd night-desk
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Open [http://127.0.0.1:8787](http://127.0.0.1:8787) after starting the server:

```bash
./run.sh
```

Demo listings load immediately.

On GNOME, `scripts/nightdesk-control.sh` starts an optional local sniper first, then Night Desk, then your default browser. **Stop both** kills the two processes.

## Live ebay.co.uk data

1. Create a **Production** app at [eBay Developers](https://developer.ebay.com/my/keys) — Sandbox keys cannot see real UK listings
2. Copy App ID → `EBAY_CLIENT_ID` and Cert ID → `EBAY_CLIENT_SECRET` in `.env` (never commit `.env`)
3. Confirm **OAuth Scopes** on that keyset includes `https://api.ebay.com/oauth/api_scope`
4. New Production keysets stay **disabled** until you complete Marketplace Account Deletion compliance (eBay emails this). For Night Desk, **apply for an exemption** — do not set up a notification URL.

   1. Open [Application Keys](https://developer.ebay.com/my/keys)
   2. Under **Production**, click **Notifications** (or the “keyset is currently disabled” link)
   3. Or go straight to [Alerts and Notifications (Production)](https://developer.ebay.com/my/push?env=production&index=0)
   4. Select **Marketplace Account Deletion**
   5. Slide **Not persisting eBay data** to **On** → **Confirm**
   6. Choose the exemption reason **I do not persist eBay data**
   7. Additional information (paste this):

      > Personal local-only research tool for ebay.co.uk auctions. Read-only Browse API on a single machine. Does not store eBay user account data, usernames, emails, or other PII. Optional local watchlist stores only public listing IDs and titles the operator pinned.

   8. **Submit**. The disabled banner should disappear; then switch Night Desk **Source** to **Live ebay.co.uk**

   Do **not** use the notification-endpoint path unless you have a public `https://` URL eBay can reach. `127.0.0.1` will not validate.

```bash
# .env
EBAY_CLIENT_ID=YourAppId
EBAY_CLIENT_SECRET=YourSecret
```

Restart the server. Status pill switches to **LIVE**.

## Tests

```bash
source .venv/bin/activate
python -m pytest -q
```

No network and no eBay keys required.

## Categories

The category tree is the **full ebay.co.uk taxonomy** (~16,000 categories), pulled from eBay’s Taxonomy API.

```bash
# Refresh after eBay category changes
.venv/bin/python scripts/refresh_categories.py
```

Or `POST /api/categories/refresh` while the desk is running with live keys. Type at least two characters in the Category box to search the tree (e.g. `motherboard`, `4000D`, `Z790`).

## How to use it

1. Pick a category (Video Games, Watches, Cameras, …)
2. Set **ending within** to 3–6 hours and **max bids** to 0 or 1
3. Hunt
4. Sort by **bargain** — top cards are 0-bid, off-hours, and/or typo titles
5. Open the eBay listing in another tab if you want to bid there
6. Pin interesting lots to the watchlist

## Legal / fair use

Uses eBay’s public Browse API with your own app credentials. Respect eBay’s API terms and rate limits. No scraping. Night Desk does not place bids.

Optional companion: a local sniper in a sibling `ebay-sniper` directory (official Offer API, dry-run by default, loopback only). Keep credentials and `data/` off git.

## License

MIT. See [LICENSE](LICENSE).
