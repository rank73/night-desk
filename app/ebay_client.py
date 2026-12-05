"""eBay Browse API client for Night Desk (EBAY_GB auctions)."""

from __future__ import annotations

import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from dotenv import load_dotenv

from app.models import Item, Money, SearchQuery, normalize_keyword

_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(_ROOT / ".env")

TOKEN_URL = "https://api.ebay.com/identity/v1/oauth2/token"
SEARCH_URL = "https://api.ebay.com/buy/browse/v1/item_summary/search"
TAXONOMY_TREE_ID_URL = (
    "https://api.ebay.com/commerce/taxonomy/v1/get_default_category_tree_id"
)
TAXONOMY_TREE_URL = "https://api.ebay.com/commerce/taxonomy/v1/category_tree/{tree_id}"
OAUTH_SCOPE = "https://api.ebay.com/oauth/api_scope"
MARKETPLACE_ID = "EBAY_GB"
LONDON = ZoneInfo("Europe/London")
_LEGACY_RE = re.compile(r"(\d{6,})")
_COUNTRY_NAMES = {"GB": "United Kingdom", "UK": "United Kingdom"}


class EbayError(Exception):
    """Raised when the eBay API request fails."""


def _aware_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _fmt_end(dt: datetime) -> str:
    return _aware_utc(dt).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _fmt_num(value: float) -> str:
    if float(value) == int(value):
        return str(int(value))
    return str(value)


def extract_legacy_id(item_id: str) -> str | None:
    if not item_id:
        return None
    parts = item_id.split("|")
    if len(parts) >= 2 and parts[1].isdigit():
        return parts[1]
    match = _LEGACY_RE.search(item_id)
    if match:
        return match.group(1)
    digits = re.sub(r"\D", "", item_id)
    return digits or None


def _parse_money(payload: Any) -> Money | None:
    if not isinstance(payload, dict) or payload.get("value") is None:
        return None
    try:
        value = float(payload["value"])
    except (TypeError, ValueError):
        return None
    currency = str(payload.get("currency") or "GBP")
    return Money(value=value, currency=currency)


def _parse_end(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    return datetime.fromisoformat(text)


def format_location(location: Any) -> str | None:
    if not isinstance(location, dict):
        return None
    city = str(location.get("city") or location.get("stateOrProvince") or "").strip()
    country_raw = str(location.get("country") or "").strip()
    country = _COUNTRY_NAMES.get(country_raw.upper(), country_raw) if country_raw else ""
    parts = [part for part in (city, country) if part]
    return ", ".join(parts) or None


def uk_time_fields(end: datetime, now: datetime) -> dict[str, Any]:
    now_utc = _aware_utc(now)
    end_utc = _aware_utc(end)
    end_uk = end_utc.astimezone(LONDON)
    return {
        "end_time_utc": end_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "end_time_uk": end_uk.isoformat(timespec="seconds"),
        "uk_hour": end_uk.hour,
        "uk_weekday": end_uk.strftime("%a"),
        "seconds_remaining": int((end_utc - now_utc).total_seconds()),
    }


def summary_to_item(summary: dict[str, Any], now: datetime) -> Item:
    item_id = str(summary.get("itemId") or summary.get("item_id") or "")
    image_payload = summary.get("image")
    image = None
    if isinstance(image_payload, dict):
        image_url = image_payload.get("imageUrl") or image_payload.get("url")
        image = str(image_url) if image_url else None

    money = _parse_money(summary.get("currentBidPrice")) or _parse_money(summary.get("price"))
    if money is None:
        money = Money(value=0.0, currency="GBP")

    shipping = None
    options = summary.get("shippingOptions") or []
    if options and isinstance(options[0], dict):
        shipping = _parse_money(options[0].get("shippingCost"))

    category_id = summary.get("categoryId")
    if not category_id:
        categories = summary.get("categories") or []
        if categories and isinstance(categories[0], dict):
            category_id = categories[0].get("categoryId")
    category_id_str = str(category_id) if category_id not in (None, "") else None

    end_raw = summary.get("itemEndDate") or summary.get("itemEndDateTime")
    if end_raw:
        end = _parse_end(str(end_raw))
    else:
        end = _aware_utc(now) + timedelta(hours=1)

    buying_options = summary.get("buyingOptions") or ["AUCTION"]
    if not isinstance(buying_options, list):
        buying_options = [str(buying_options)]
    buying_options = [str(opt) for opt in buying_options]

    url = str(summary.get("itemWebUrl") or summary.get("itemHref") or "")
    legacy_id = extract_legacy_id(item_id)
    if not url and legacy_id:
        url = f"https://www.ebay.co.uk/itm/{legacy_id}"

    condition = summary.get("condition")
    condition_str = str(condition) if condition not in (None, "") else None

    fields = uk_time_fields(end, now)
    return Item(
        item_id=item_id,
        legacy_id=legacy_id,
        title=str(summary.get("title") or ""),
        url=url,
        image=image,
        current_price=money,
        shipping=shipping,
        bid_count=int(summary.get("bidCount") or 0),
        condition=condition_str,
        location=format_location(summary.get("itemLocation")),
        buying_options=buying_options,
        category_id=category_id_str,
        **fields,
    )


class EbayClient:
    def __init__(self, client_id: str | None, client_secret: str | None) -> None:
        self.client_id = (client_id or "").strip()
        self.client_secret = (client_secret or "").strip()
        self._token: str | None = None
        self._token_deadline: float = 0.0
        self._http = httpx.Client(timeout=20.0)

    @property
    def has_credentials(self) -> bool:
        return bool(self.client_id and self.client_secret)

    def get_token(self) -> str:
        if not self.has_credentials:
            raise EbayError("Set EBAY_CLIENT_ID and EBAY_CLIENT_SECRET in .env")
        if self._token and time.time() < self._token_deadline:
            return self._token
        try:
            response = self._http.post(
                TOKEN_URL,
                auth=(self.client_id, self.client_secret),
                data={
                    "grant_type": "client_credentials",
                    "scope": OAUTH_SCOPE,
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
        except httpx.HTTPError as exc:
            raise EbayError(f"eBay token request failed: {exc}") from exc
        if response.status_code >= 400:
            body = response.text[:400]
            if response.status_code == 401:
                raise EbayError(
                    "eBay rejected the Production credentials (invalid_client). "
                    "New keysets are often inactive for minutes to days until eBay "
                    "finishes review. Confirm App ID + Cert ID from the Production "
                    "column (not Sandbox), then Hunt in Demo until Live works."
                )
            raise EbayError(f"eBay token error {response.status_code}: {body}")
        try:
            payload = response.json()
        except ValueError as exc:
            raise EbayError("eBay token response was not JSON") from exc
        token = payload.get("access_token")
        if not token:
            raise EbayError("eBay token response missing access_token")
        expires_in = int(payload.get("expires_in") or 7200)
        self._token = str(token)
        self._token_deadline = time.time() + max(expires_in - 60, 0)
        return self._token

    def build_filter(
        self,
        hours: int,
        max_bids: int,
        min_price: float | None,
        max_price: float | None,
        now: datetime,
    ) -> str:
        start = _aware_utc(now)
        end = start + timedelta(hours=hours)
        parts = [
            "buyingOptions:{AUCTION}",
            f"bidCount:[..{int(max_bids)}]",
            f"itemEndDate:[{_fmt_end(start)}..{_fmt_end(end)}]",
            "priceCurrency:GBP",
        ]
        # Browse filter is comma-separated; httpx encodes the query value.
        if min_price is not None or max_price is not None:
            lo = _fmt_num(min_price) if min_price is not None else ""
            hi = _fmt_num(max_price) if max_price is not None else ""
            parts.append(f"price:[{lo}..{hi}]")
        return ",".join(parts)

    def search(self, query: SearchQuery, now: datetime | None = None) -> tuple[list[Item], int]:
        now = _aware_utc(now or datetime.now(timezone.utc))
        token = self.get_token()
        keyword = normalize_keyword(query.q)
        params: dict[str, str | int] = {
            "sort": "endingSoonest",
            "limit": int(query.limit),
            "offset": max(int(query.offset), 0),
            "filter": self.build_filter(
                query.hours, query.max_bids, query.min_price, query.max_price, now
            ),
        }
        if query.category_id:
            params["category_ids"] = query.category_id
        if keyword:
            params["q"] = keyword
        if not query.category_id and not keyword:
            raise EbayError(
                "category_id or a keyword is required "
                "(use * with a category, or omit both to scan top-level categories)"
            )
        summaries, total = self._get_summaries(token, params)
        return self._summaries_to_items(summaries, now), total

    def search_categories(
        self,
        query: SearchQuery,
        category_ids: list[str],
        now: datetime | None = None,
    ) -> list[Item]:
        now = _aware_utc(now or datetime.now(timezone.utc))
        token = self.get_token()
        ids = [str(cid).strip() for cid in category_ids if str(cid).strip()]
        if not ids:
            return []
        per_page = max(8, min(int(query.limit), 25))
        filt = self.build_filter(
            query.hours, query.max_bids, query.min_price, query.max_price, now
        )

        def one(category_id: str) -> list[dict[str, Any]]:
            params: dict[str, str | int] = {
                "sort": "endingSoonest",
                "limit": per_page,
                "filter": filt,
                "category_ids": category_id,
            }
            page, _total = self._get_summaries(token, params)
            return page

        summaries: list[dict[str, Any]] = []
        workers = min(8, len(ids))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(one, cid): cid for cid in ids}
            for future in as_completed(futures):
                try:
                    summaries.extend(future.result())
                except EbayError:
                    continue
        items = self._summaries_to_items(summaries, now)
        seen: set[str] = set()
        unique: list[Item] = []
        for item in items:
            if item.item_id in seen:
                continue
            seen.add(item.item_id)
            unique.append(item)
        return unique

    def _get_summaries(
        self, token: str, params: dict[str, str | int]
    ) -> tuple[list[dict[str, Any]], int]:
        try:
            response = httpx.get(
                SEARCH_URL,
                headers={
                    "Authorization": f"Bearer {token}",
                    "X-EBAY-C-MARKETPLACE-ID": MARKETPLACE_ID,
                },
                params=params,
                timeout=20.0,
            )
        except httpx.HTTPError as exc:
            raise EbayError(f"eBay search failed: {exc}") from exc
        if response.status_code >= 400:
            raise EbayError(
                f"eBay search error {response.status_code}: {response.text[:400]}"
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise EbayError("eBay search response was not JSON") from exc
        summaries = list(payload.get("itemSummaries") or [])
        try:
            total = int(payload.get("total") or len(summaries))
        except (TypeError, ValueError):
            total = len(summaries)
        return summaries, total

    def _summaries_to_items(
        self, summaries: list[dict[str, Any]], now: datetime
    ) -> list[Item]:
        return [summary_to_item(summary, now) for summary in summaries]

    def fetch_category_tree(self) -> dict[str, Any]:
        token = self.get_token()
        headers = {
            "Authorization": f"Bearer {token}",
            "X-EBAY-C-MARKETPLACE-ID": MARKETPLACE_ID,
        }
        try:
            tree_id_resp = self._http.get(
                TAXONOMY_TREE_ID_URL,
                headers=headers,
                params={"marketplace_id": MARKETPLACE_ID},
                timeout=30.0,
            )
        except httpx.HTTPError as exc:
            raise EbayError(f"eBay taxonomy id failed: {exc}") from exc
        if tree_id_resp.status_code >= 400:
            raise EbayError(
                f"eBay taxonomy id error {tree_id_resp.status_code}: {tree_id_resp.text[:400]}"
            )
        tree_id = str((tree_id_resp.json() or {}).get("categoryTreeId") or "")
        if not tree_id:
            raise EbayError("eBay taxonomy response missing categoryTreeId")
        try:
            tree_resp = self._http.get(
                TAXONOMY_TREE_URL.format(tree_id=tree_id),
                headers=headers,
                timeout=60.0,
            )
        except httpx.HTTPError as exc:
            raise EbayError(f"eBay category tree failed: {exc}") from exc
        if tree_resp.status_code >= 400:
            raise EbayError(
                f"eBay category tree error {tree_resp.status_code}: {tree_resp.text[:400]}"
            )
        payload = tree_resp.json()
        payload["_tree_id"] = tree_id
        return payload


_client: EbayClient | None = None


def get_client() -> EbayClient:
    load_dotenv(_ROOT / ".env")
    client_id = os.getenv("EBAY_CLIENT_ID") or ""
    client_secret = os.getenv("EBAY_CLIENT_SECRET") or ""
    global _client
    if (
        _client is None
        or _client.client_id != client_id.strip()
        or _client.client_secret != client_secret.strip()
    ):
        _client = EbayClient(client_id, client_secret)
    return _client
