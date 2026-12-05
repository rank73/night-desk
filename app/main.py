"""Night Desk FastAPI app."""

from __future__ import annotations

import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo

import httpx

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.categories import get_tree, refresh_from_ebay
from app.demo_data import demo_items
from app.ebay_client import EbayError, get_client
from app.models import (
    SearchHighlights,
    SearchQuery,
    SearchResponse,
    SortKey,
    SourceMode,
    StatusResponse,
    WatchlistBody,
    SendSnipeBody,
    normalize_keyword,
)
from app.signals import apply_signals
from app.sniper_proxy import mount_sniper_proxy
from app import watchlist as watchlist_store

APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = APP_DIR / "static"
LONDON = ZoneInfo("Europe/London")
_HUNT_TTL = 90.0
_SNIPER_URL = os.getenv("SNIPER_URL", "http://127.0.0.1:8765").rstrip("/")
_EBAY_PAGE_MAX = 200
_hunt_lock = threading.Lock()
_hunt_cache: dict[str, Any] = {
    "key": None,
    "items": [],
    "total": 0,
    "expires": 0.0,
}

app = FastAPI(title="Night Desk")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost",
        "http://127.0.0.1",
        "http://localhost:8787",
        "http://127.0.0.1:8787",
    ],
    allow_origin_regex=r"https?://(localhost|127\.0\.0\.1)(:\d+)?",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _uk_now() -> datetime:
    return datetime.now(LONDON)


def _resolve_source(source: SourceMode, has_credentials: bool) -> Literal["demo", "live"]:
    if source == "demo":
        return "demo"
    if source == "live":
        if not has_credentials:
            raise HTTPException(
                status_code=400,
                detail="Set EBAY_CLIENT_ID and EBAY_CLIENT_SECRET in .env",
            )
        return "live"
    return "live" if has_credentials else "demo"


def _highlights(items: list[Item]) -> SearchHighlights:
    return SearchHighlights(
        off_hours=sum(1 for item in items if item.signals and item.signals.off_hours.flag),
        typos=sum(1 for item in items if item.signals and item.signals.typo.flag),
        zero_bids=sum(1 for item in items if item.bid_count == 0),
        ending_soon=sum(
            1 for item in items if item.signals and item.signals.ending_soon.flag
        ),
    )


def _sort_items(items: list[Item], sort: SortKey) -> list[Item]:
    if sort == "bargain":
        return sorted(
            items,
            key=lambda item: (
                -(item.signals.bargain_score if item.signals else 0),
                item.seconds_remaining,
            ),
        )
    if sort == "ending":
        return sorted(items, key=lambda item: item.seconds_remaining)
    if sort == "bids":
        return sorted(items, key=lambda item: (item.bid_count, item.seconds_remaining))
    return sorted(
        items, key=lambda item: (item.current_price.value, item.seconds_remaining)
    )


@app.get("/api/status", response_model=StatusResponse)
def api_status(source: SourceMode = "auto") -> StatusResponse:
    has_credentials = get_client().has_credentials
    if source == "demo":
        mode = "demo"
    elif source == "live" and has_credentials:
        mode = "live"
    else:
        mode = "live" if has_credentials else "demo"
    return StatusResponse(
        mode=mode,
        has_credentials=has_credentials,
        uk_now=_uk_now().isoformat(timespec="seconds"),
    )


@app.get("/api/categories")
def api_categories(q: str | None = None) -> dict:
    return get_tree(q)


@app.post("/api/categories/refresh")
def api_categories_refresh() -> dict:
    client = get_client()
    if not client.has_credentials:
        raise HTTPException(
            status_code=400,
            detail="Set EBAY_CLIENT_ID and EBAY_CLIENT_SECRET in .env",
        )
    try:
        refresh_from_ebay()
    except EbayError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    tree = get_tree(None)
    tree["refreshed"] = True
    return tree


@app.get("/api/search", response_model=SearchResponse)
def api_search(
    category_id: str | None = None,
    q: str = "",
    hours: int = Query(6, ge=1, le=72),
    max_bids: int = Query(1, ge=0),
    min_price: float | None = None,
    max_price: float | None = None,
    limit: int = Query(80, ge=1, le=200),
    offset: int = Query(0, ge=0),
    source: SourceMode = "auto",
    sort: SortKey = "bargain",
) -> SearchResponse:
    query = SearchQuery(
        category_id=category_id,
        q=normalize_keyword(q),
        hours=hours,
        max_bids=max_bids,
        min_price=min_price,
        max_price=max_price,
        limit=limit,
        offset=offset,
        source=source,
        sort=sort,
    )
    client = get_client()
    resolved = _resolve_source(query.source, client.has_credentials)
    now = datetime.now(timezone.utc)
    warning: str | None = None
    sitewide = resolved == "live" and not query.category_id and not query.q
    start = query.offset
    page_size = query.limit
    total = 0

    def page_from(pool: list) -> list:
        nonlocal total
        total = len(pool)
        return pool[start : start + page_size]

    if resolved == "demo":
        pool = demo_items(
            now,
            query.category_id,
            query.q,
            query.hours,
            query.max_bids,
            query.min_price,
            query.max_price,
            10_000,
        )
        pool = [apply_signals(item, now=now) for item in pool]
        pool = _sort_items(pool, query.sort)
        items = page_from(pool)
    else:
        try:
            cache_key = (
                sitewide,
                query.category_id or "",
                query.q,
                query.hours,
                query.max_bids,
                query.min_price,
                query.max_price,
                query.sort,
            )
            with _hunt_lock:
                fresh = (
                    _hunt_cache["key"] == cache_key
                    and time.time() < _hunt_cache["expires"]
                    and _hunt_cache["items"]
                )
                if query.offset == 0 or not fresh:
                    if sitewide:
                        top = [
                            str(node["id"])
                            for node in (get_tree(None).get("categories") or [])
                            if node.get("id")
                        ]
                        pool = client.search_categories(query, top, now=now)
                        reported = len(pool)
                        warning = (
                            f"Keyword * — scanned {len(top)} top-level ebay.co.uk categories "
                            f"ending within {query.hours}h. Showing {page_size} at a time."
                        )
                    else:
                        wide = query.model_copy(
                            update={"limit": _EBAY_PAGE_MAX, "offset": 0}
                        )
                        pool, reported = client.search(wide, now=now)
                        warning = (
                            "Showing "
                            f"{page_size} at a time"
                            + (" in this category." if query.category_id else ".")
                        )
                    pool = [apply_signals(item, now=now) for item in pool]
                    pool = _sort_items(pool, query.sort)
                    _hunt_cache["key"] = cache_key
                    _hunt_cache["items"] = pool
                    _hunt_cache["total"] = max(int(reported or 0), len(pool))
                    _hunt_cache["expires"] = time.time() + _HUNT_TTL
                else:
                    pool = _hunt_cache["items"]
                    warning = (
                        f"Next {page_size} from the last hunt "
                        f"({_hunt_cache['total']} listings)."
                    )

                need = start + page_size
                if (
                    not sitewide
                    and need > len(pool)
                    and _hunt_cache["total"] > len(pool)
                ):
                    more_q = query.model_copy(
                        update={"limit": _EBAY_PAGE_MAX, "offset": len(pool)}
                    )
                    extra, reported = client.search(more_q, now=now)
                    extra = [apply_signals(item, now=now) for item in extra]
                    seen = {item.item_id for item in pool}
                    for item in extra:
                        if item.item_id not in seen:
                            pool.append(item)
                            seen.add(item.item_id)
                    pool = _sort_items(pool, query.sort)
                    _hunt_cache["items"] = pool
                    _hunt_cache["total"] = max(
                        int(reported or 0), len(pool), _hunt_cache["total"]
                    )

                items = page_from(pool)
                total = max(total, int(_hunt_cache["total"] or 0), start + len(items))
        except EbayError as exc:
            message = str(exc)
            if query.source == "auto" and "invalid_client" in message.lower():
                pool = demo_items(
                    now,
                    query.category_id,
                    query.q,
                    query.hours,
                    query.max_bids,
                    query.min_price,
                    query.max_price,
                    10_000,
                )
                pool = [apply_signals(item, now=now) for item in pool]
                pool = _sort_items(pool, query.sort)
                items = page_from(pool)
                resolved = "demo"
                warning = message
            else:
                raise HTTPException(status_code=502, detail=message) from exc
    has_more = start + len(items) < total
    return SearchResponse(
        source=resolved,
        query=query.model_dump(),
        total=total,
        offset=start,
        limit=page_size,
        has_more=has_more,
        highlights=_highlights(items),
        items=items,
        warning=warning,
    )


@app.get("/api/watchlist")
def api_watchlist_get() -> dict:
    return {"items": [entry.model_dump() for entry in watchlist_store.list_items()]}


@app.post("/api/watchlist")
def api_watchlist_post(body: WatchlistBody) -> dict:
    entry = watchlist_store.add(body)
    return entry.model_dump()


@app.delete("/api/watchlist/{item_id:path}")
def api_watchlist_delete(item_id: str) -> dict:
    if not watchlist_store.remove(item_id):
        raise HTTPException(status_code=404, detail="Watchlist item not found")
    return {"ok": True}


def _sniper_url() -> str:
    return os.getenv("SNIPER_URL", "http://127.0.0.1:8765").rstrip("/")


def _sniper_tls_kwargs(url: str) -> dict[str, Any]:
    return {"verify": False} if url.startswith("https://") else {}


@app.get("/api/sniper/status")
def api_sniper_status() -> dict:
    url = _sniper_url()
    try:
        response = httpx.get(
            f"{url}/api/health", timeout=2.0, **_sniper_tls_kwargs(url)
        )
        body: Any
        try:
            body = response.json()
        except ValueError:
            body = response.text[:200]
        return {"up": response.status_code == 200, "url": url, "detail": body}
    except httpx.HTTPError as exc:
        return {"up": False, "url": url, "detail": str(exc)}


@app.post("/api/sniper/snipe")
def api_sniper_snipe(body: SendSnipeBody) -> dict:
    if not body.confirm_spending_limit:
        raise HTTPException(
            status_code=400,
            detail="Confirm that the maximum bid is a spending limit.",
        )
    item = (body.item_number or body.url or "").strip()
    if not item:
        raise HTTPException(status_code=400, detail="item_number or url is required")
    url = _sniper_url()
    payload = {
        "item_number": item,
        "max_amount": body.max_amount,
        "currency": body.currency or "GBP",
        "lead_seconds": body.lead_seconds,
        "mode": body.mode,
        "confirm_spending_limit": True,
    }
    try:
        response = httpx.post(
            f"{url}/api/snipes",
            json=payload,
            headers={
                "Origin": url,
                "Referer": url + "/",
                "Content-Type": "application/json",
            },
            timeout=20.0,
            **_sniper_tls_kwargs(url),
        )
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Sniper is not running at {url} ({exc}). Start it with: python -m ebay_sniper",
        ) from exc
    try:
        data = response.json()
    except ValueError:
        data = {"detail": response.text[:400]}
    if response.status_code >= 400:
        detail = data.get("message") or data.get("detail") or data
        raise HTTPException(status_code=response.status_code, detail=detail)
    return data


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


mount_sniper_proxy(app)

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
