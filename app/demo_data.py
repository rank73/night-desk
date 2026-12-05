"""Realistic UK auction fixtures generated relative to `now`."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app.models import Item, Money

LONDON = ZoneInfo("Europe/London")


def _aware(now: datetime) -> datetime:
    if now.tzinfo is None:
        return now.replace(tzinfo=timezone.utc)
    return now


def _uk_parts(end: datetime, now: datetime) -> dict:
    now_utc = _aware(now).astimezone(timezone.utc)
    end_utc = _aware(end).astimezone(timezone.utc)
    end_uk = end_utc.astimezone(LONDON)
    return {
        "end_time_utc": end_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "end_time_uk": end_uk.isoformat(timespec="seconds"),
        "uk_hour": end_uk.hour,
        "uk_weekday": end_uk.strftime("%a"),
        "seconds_remaining": int((end_utc - now_utc).total_seconds()),
    }


def _next_uk(now: datetime, hour: int, minute: int, weekday: int | None = None) -> datetime:
    now_uk = _aware(now).astimezone(LONDON)
    candidate = now_uk.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if weekday is None:
        if candidate <= now_uk:
            candidate += timedelta(days=1)
        return candidate
    days = (weekday - candidate.weekday()) % 7
    candidate += timedelta(days=days)
    if candidate <= now_uk:
        candidate += timedelta(days=7)
    return candidate


def _off_hours_end(now: datetime) -> datetime:
    now_a = _aware(now)
    now_uk = now_a.astimezone(LONDON)
    plus3 = (now_uk + timedelta(hours=3)).replace(minute=14, second=0, microsecond=0)
    if plus3 > now_uk and plus3.hour <= 5:
        return plus3
    two_h = now_a + timedelta(hours=2)
    two_uk = two_h.astimezone(LONDON)
    if two_uk.hour <= 5:
        return two_uk.replace(second=0, microsecond=0)
    for hours in range(2, 73):
        candidate = (now_uk + timedelta(hours=hours)).replace(minute=14, second=0, microsecond=0)
        if candidate > now_uk and candidate.hour <= 5:
            return candidate
    return _next_uk(now_a, 3, 14)


def _weekday_2330(now: datetime) -> datetime:
    now_uk = _aware(now).astimezone(LONDON)
    for days in range(0, 8):
        candidate = (now_uk + timedelta(days=days)).replace(
            hour=23, minute=30, second=0, microsecond=0
        )
        if candidate > now_uk and candidate.weekday() < 5:
            return candidate
    return _next_uk(now, 23, 30)


def _item(
    now: datetime,
    end: datetime,
    *,
    item_id: str,
    title: str,
    price: float,
    bid_count: int,
    category_id: str,
    location: str,
    condition: str = "Used",
    shipping: float | None = 3.99,
    image: bool = True,
) -> Item:
    parts = item_id.split("|")
    legacy = parts[1] if len(parts) >= 2 and parts[1].isdigit() else None
    url = f"https://www.ebay.co.uk/itm/{legacy or item_id}"
    image_url = (
        f"https://i.ebayimg.com/images/g/demo{legacy or 'x'}/s-l1600.jpg" if image else None
    )
    ship = Money(value=shipping, currency="GBP") if shipping is not None else None
    return Item(
        item_id=item_id,
        legacy_id=legacy,
        title=title,
        url=url,
        image=image_url,
        current_price=Money(value=price, currency="GBP"),
        shipping=ship,
        bid_count=bid_count,
        condition=condition,
        location=location,
        buying_options=["AUCTION"],
        category_id=category_id,
        **_uk_parts(end, now),
    )


def _catalogue(now: datetime) -> list[Item]:
    now = _aware(now)
    sunday_0400 = _next_uk(now, 4, 0, weekday=6)
    weekday_2330 = _weekday_2330(now)
    window_end = now + timedelta(hours=6)
    sunday_in_window = now < sunday_0400 <= window_end
    sunday_survivor = sunday_0400 if sunday_in_window else now + timedelta(minutes=90)

    return [
        _item(
            now,
            _off_hours_end(now),
            item_id="v1|110000000001|0",
            title="Nikie Air Max 90 size 9",
            price=12.5,
            bid_count=0,
            category_id="3034",
            location="Manchester, United Kingdom",
        ),
        _item(
            now,
            now + timedelta(hours=4),
            item_id="v1|110000000002|0",
            title="Sony PlayStation 5 Disc Console White",
            price=349.99,
            bid_count=0,
            category_id="1249",
            location="Leeds, United Kingdom",
            condition="Opened – never used",
        ),
        _item(
            now,
            now + timedelta(hours=5),
            item_id="v1|110000000003|0",
            title="Rolex Submariner Date 16610 Steel",
            price=8500.0,
            bid_count=8,
            category_id="260324",
            location="London, United Kingdom",
            condition="Used",
            shipping=12.5,
        ),
        _item(
            now,
            now + timedelta(minutes=8),
            item_id="v1|110000000004|0",
            title="Samsung Galaxy S23 128GB Unlocked",
            price=179.0,
            bid_count=1,
            category_id="9355",
            location="Birmingham, United Kingdom",
        ),
        _item(
            now,
            now + timedelta(hours=2, minutes=30),
            item_id="v1|110000000005|0",
            title="Cannon EOS 250D Digital SLR Camera 18-55mm",
            price=88.0,
            bid_count=0,
            category_id="31388",
            location="Bristol, United Kingdom",
        ),
        _item(
            now,
            now + timedelta(hours=3, minutes=30),
            item_id="v1|110000000006|0",
            title="Sony Playstatoin 5 Digital Edition Console",
            price=265.0,
            bid_count=0,
            category_id="1249",
            location="Glasgow, United Kingdom",
        ),
        _item(
            now,
            now + timedelta(hours=2),
            item_id="v1|110000000007|0",
            title="Samung Galaxy S22 256GB Unlocked",
            price=95.0,
            bid_count=0,
            category_id="9355",
            location="Sheffield, United Kingdom",
        ),
        _item(
            now,
            now + timedelta(hours=1, minutes=30),
            item_id="v1|110000000008|0",
            title="Microsoft Xbos Series X 1TB Console",
            price=210.0,
            bid_count=0,
            category_id="1249",
            location="Liverpool, United Kingdom",
        ),
        _item(
            now,
            now + timedelta(hours=4, minutes=30),
            item_id="v1|110000000009|0",
            title="Addidas Gazelle trainers UK 8 navy",
            price=18.0,
            bid_count=0,
            category_id="3034",
            location="Cardiff, United Kingdom",
        ),
        _item(
            now,
            sunday_0400,
            item_id="v1|110000000010|0",
            title="Omega Seamaster quartz dress watch — Sunday 04:00 UK end",
            price=42.0,
            bid_count=0,
            category_id="260324",
            location="Edinburgh, United Kingdom",
        ),
        _item(
            now,
            sunday_survivor,
            item_id="v1|110000000011|0",
            title="Casio F-91W classic digital watch (Sunday-night sleeper)",
            price=6.5,
            bid_count=0,
            category_id="260324",
            location="Newcastle, United Kingdom",
            shipping=None,
        ),
        _item(
            now,
            weekday_2330,
            item_id="v1|110000000012|0",
            title="Bose QuietComfort 45 wireless headphones",
            price=74.0,
            bid_count=0,
            category_id="14969",
            location="Nottingham, United Kingdom",
        ),
        _item(
            now,
            now + timedelta(minutes=50),
            item_id="v1|110000000013|0",
            title="Apple iPhone 12 64GB Unlocked Black",
            price=120.0,
            bid_count=0,
            category_id="9355",
            location="Belfast, United Kingdom",
            shipping=None,
        ),
        _item(
            now,
            now + timedelta(hours=5, minutes=30),
            item_id="v1|110000000014|0",
            title="Nintendo Switch OLED White Handheld Console",
            price=155.0,
            bid_count=0,
            category_id="1249",
            location="Southampton, United Kingdom",
            image=False,
        ),
        _item(
            now,
            now + timedelta(minutes=70),
            item_id="v1|110000000015|0",
            title="LEGO Star Wars 75192 UCS Millennium Falcon box only",
            price=0.99,
            bid_count=0,
            category_id="19019",
            location="York, United Kingdom",
            shipping=4.5,
        ),
        _item(
            now,
            now + timedelta(hours=3),
            item_id="v1|110000000016|0",
            title="Vintage 1990s Men's 'North Face' Puffer, Navy, XL — see pics!! (collection only, Manchester)",
            price=22.0,
            bid_count=0,
            category_id="1059",
            location="Manchester, United Kingdom",
        ),
        _item(
            now,
            now + timedelta(minutes=20),
            item_id="v1|110000000017|0",
            title="Dyson V11 Absolute cordless vacuum cleaner",
            price=88.0,
            bid_count=0,
            category_id="20601",
            location="Brighton, United Kingdom",
        ),
        _item(
            now,
            now + timedelta(minutes=40),
            item_id="v1|110000000018|0",
            title="Canon EOS 90D body only — excellent condition",
            price=410.0,
            bid_count=1,
            category_id="31388",
            location="Oxford, United Kingdom",
        ),
        _item(
            now,
            now + timedelta(hours=1, minutes=10),
            item_id="v1|110000000019|0",
            title="Pokemon Charizard Base Set holographic card",
            price=55.0,
            bid_count=2,
            category_id="165800",
            location="Cambridge, United Kingdom",
        ),
        _item(
            now,
            now + timedelta(hours=2, minutes=15),
            item_id="v1|110000000020|0",
            title="Apple MacBook Air M1 13-inch 8GB 256GB Space Grey",
            price=390.0,
            bid_count=0,
            category_id="175672",
            location="Reading, United Kingdom",
            condition="Good - Refurbished",
        ),
    ]


def demo_items(
    now: datetime,
    category_id: str | None,
    q: str,
    hours: int,
    max_bids: int,
    min_price: float | None,
    max_price: float | None,
    limit: int,
) -> list[Item]:
    from app.models import normalize_keyword

    needle = normalize_keyword(q).lower()
    window = hours * 3600
    matched: list[Item] = []
    for item in _catalogue(now):
        if item.seconds_remaining <= 0 or item.seconds_remaining > window:
            continue
        if category_id and item.category_id != category_id:
            continue
        if needle and needle not in item.title.lower():
            continue
        if item.bid_count > max_bids:
            continue
        value = item.current_price.value
        if min_price is not None and value < min_price:
            continue
        if max_price is not None and value > max_price:
            continue
        matched.append(item)
        if len(matched) >= limit:
            break
    return matched
