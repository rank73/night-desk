from __future__ import annotations

from datetime import datetime, timezone

from app.ebay_client import EbayClient, summary_to_item
from app.models import normalize_keyword


def test_normalize_keyword_wildcards() -> None:
    assert normalize_keyword("*") == ""
    assert normalize_keyword(" * ") == ""
    assert normalize_keyword("ANY") == ""
    assert normalize_keyword("all") == ""
    assert normalize_keyword("") == ""
    assert normalize_keyword("LGA1155") == "LGA1155"


def test_build_filter_contains_core_clauses() -> None:
    client = EbayClient("", "")
    now = datetime(2026, 9, 10, 12, 0, 0, tzinfo=timezone.utc)
    filt = client.build_filter(6, 1, None, None, now)
    assert "AUCTION" in filt
    assert "bidCount" in filt
    assert "itemEndDate" in filt
    assert "priceCurrency" in filt
    assert "buyingOptions:{AUCTION}" in filt
    assert "bidCount:[..1]" in filt
    assert "priceCurrency:GBP" in filt
    assert "2026-09-10T12:00:00.000Z" in filt
    assert "2026-09-10T18:00:00.000Z" in filt
    assert "price:[" not in filt


def test_build_filter_includes_price_range() -> None:
    client = EbayClient("", "")
    now = datetime(2026, 9, 10, 12, 0, 0, tzinfo=timezone.utc)
    filt = client.build_filter(6, 0, 10, 50, now)
    assert "price:[10..50]" in filt
    assert "bidCount:[..0]" in filt


def test_summary_to_item_mapping() -> None:
    now = datetime(2026, 9, 11, 0, 44, 0, tzinfo=timezone.utc)
    summary = {
        "itemId": "v1|123456789012|0",
        "title": "Nikie Air Max 90 size 9",
        "itemWebUrl": "https://www.ebay.co.uk/itm/123456789012",
        "image": {"imageUrl": "https://i.ebayimg.com/images/g/x/s-l1600.jpg"},
        "price": {"value": "10.00", "currency": "GBP"},
        "currentBidPrice": {"value": "12.50", "currency": "GBP"},
        "shippingOptions": [{"shippingCost": {"value": "3.99", "currency": "GBP"}}],
        "bidCount": 0,
        "condition": "Used",
        "itemLocation": {"city": "Manchester", "country": "GB"},
        "itemEndDate": "2026-09-11T02:14:00.000Z",
        "buyingOptions": ["AUCTION"],
        "categoryId": "3034",
    }
    item = summary_to_item(summary, now)
    assert item.item_id == "v1|123456789012|0"
    assert item.legacy_id == "123456789012"
    assert item.title == "Nikie Air Max 90 size 9"
    assert item.url == "https://www.ebay.co.uk/itm/123456789012"
    assert item.image == "https://i.ebayimg.com/images/g/x/s-l1600.jpg"
    assert item.current_price.value == 12.5
    assert item.current_price.currency == "GBP"
    assert item.shipping is not None
    assert item.shipping.value == 3.99
    assert item.bid_count == 0
    assert item.condition == "Used"
    assert item.location == "Manchester, United Kingdom"
    assert item.end_time_utc == "2026-09-11T02:14:00Z"
    assert item.uk_hour == 3
    assert item.uk_weekday == "Fri"
    assert item.seconds_remaining == 5400
    assert item.buying_options == ["AUCTION"]
    assert item.category_id == "3034"
    assert item.signals is None


def test_summary_to_item_missing_image_and_shipping() -> None:
    now = datetime(2026, 9, 10, 12, 0, 0, tzinfo=timezone.utc)
    summary = {
        "itemId": "v1|555|0",
        "title": "No extras",
        "itemWebUrl": "https://www.ebay.co.uk/itm/555",
        "price": {"value": "1.00", "currency": "GBP"},
        "itemEndDate": "2026-09-10T13:00:00.000Z",
        "categories": [{"categoryId": "1249"}],
    }
    item = summary_to_item(summary, now)
    assert item.image is None
    assert item.shipping is None
    assert item.legacy_id == "555"
    assert item.category_id == "1249"
