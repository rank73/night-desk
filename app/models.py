"""Shared shapes for Night Desk. Keep this module free of I/O."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


Severity = Literal["high", "medium", "low"]
SortKey = Literal["bargain", "ending", "bids", "price"]
SourceMode = Literal["demo", "live", "auto"]


class Money(BaseModel):
    value: float
    currency: str = "GBP"


class TypoMatch(BaseModel):
    token: str
    suggestion: str
    distance: int


class SignalFlag(BaseModel):
    flag: bool
    severity: Severity | None = None
    score: int = 0
    reason: str = ""
    matches: list[TypoMatch] = Field(default_factory=list)


class ItemSignals(BaseModel):
    off_hours: SignalFlag
    typo: SignalFlag
    low_bids: SignalFlag
    ending_soon: SignalFlag
    bargain_score: int = 0


class Item(BaseModel):
    item_id: str
    legacy_id: str | None = None
    title: str
    url: str
    image: str | None = None
    current_price: Money
    shipping: Money | None = None
    bid_count: int = 0
    condition: str | None = None
    location: str | None = None
    end_time_utc: str
    end_time_uk: str
    uk_hour: int
    uk_weekday: str
    seconds_remaining: int
    buying_options: list[str] = Field(default_factory=lambda: ["AUCTION"])
    category_id: str | None = None
    signals: ItemSignals | None = None


class Category(BaseModel):
    id: str
    name: str
    children: list[Category] = Field(default_factory=list)


KEYWORD_WILDCARDS = frozenset({"", "*", "%", "any", "all"})


def normalize_keyword(q: str | None) -> str:
    text = (q or "").strip()
    if text.lower() in KEYWORD_WILDCARDS:
        return ""
    return text


class SearchQuery(BaseModel):
    category_id: str | None = None
    q: str = ""
    hours: int = 6
    max_bids: int = 1
    min_price: float | None = None
    max_price: float | None = None
    limit: int = 50
    offset: int = 0
    source: SourceMode = "auto"
    sort: SortKey = "bargain"


class SearchHighlights(BaseModel):
    off_hours: int = 0
    typos: int = 0
    zero_bids: int = 0
    ending_soon: int = 0


class SearchResponse(BaseModel):
    source: Literal["demo", "live"]
    query: dict[str, Any]
    total: int
    offset: int = 0
    limit: int = 50
    has_more: bool = False
    highlights: SearchHighlights
    items: list[Item]
    warning: str | None = None


class StatusResponse(BaseModel):
    app: str = "night-desk"
    marketplace: str = "EBAY_GB"
    mode: Literal["demo", "live"]
    has_credentials: bool
    uk_now: str


class WatchlistEntry(BaseModel):
    item_id: str
    title: str
    url: str
    notes: str = ""
    pinned_at: str


class WatchlistBody(BaseModel):
    item_id: str
    title: str
    url: str
    notes: str = ""


class SendSnipeBody(BaseModel):
    item_number: str = ""
    url: str = ""
    max_amount: str
    currency: str = "GBP"
    lead_seconds: int = 5
    mode: Literal["dry_run", "live"] = "dry_run"
    confirm_spending_limit: bool = False
