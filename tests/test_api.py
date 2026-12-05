from __future__ import annotations

from fastapi.testclient import TestClient


def test_status_demo_without_credentials(client: TestClient) -> None:
    response = client.get("/api/status")
    assert response.status_code == 200
    payload = response.json()
    assert payload["app"] == "night-desk"
    assert payload["marketplace"] == "EBAY_GB"
    assert payload["mode"] == "demo"
    assert payload["has_credentials"] is False
    assert payload["uk_now"]


def test_categories_include_video_games(client: TestClient) -> None:
    response = client.get("/api/categories")
    assert response.status_code == 200
    payload = response.json()
    assert "categories" in payload
    assert "leaves" in payload
    blob = str(payload)
    assert "Video Games" in blob
    assert payload.get("node_count", 0) > 100


def test_categories_search_motherboard(client: TestClient) -> None:
    response = client.get("/api/categories", params={"q": "motherboard"})
    assert response.status_code == 200
    payload = response.json()
    blob = str(payload).lower()
    assert "motherboard" in blob
    assert any("131511" == leaf.get("id") for leaf in payload.get("leaves") or []) or "131511" in str(payload)


def test_sniper_status_when_down(client: TestClient) -> None:
    response = client.get("/api/sniper/status")
    assert response.status_code == 200
    payload = response.json()
    assert "up" in payload
    assert "url" in payload


def test_send_snipe_requires_confirmation(client: TestClient) -> None:
    response = client.post(
        "/api/sniper/snipe",
        json={"item_number": "123456789012", "max_amount": "10.00", "confirm_spending_limit": False},
    )
    assert response.status_code == 400


def test_demo_search_paginates(client: TestClient) -> None:
    first = client.get("/api/search", params={"source": "demo", "q": "*", "hours": 72, "max_bids": 20, "limit": 5, "offset": 0})
    assert first.status_code == 200
    page = first.json()
    assert len(page["items"]) == 5
    assert page["has_more"] is True
    assert page["total"] > 5
    second = client.get("/api/search", params={"source": "demo", "q": "*", "hours": 72, "max_bids": 20, "limit": 5, "offset": 5})
    assert second.status_code == 200
    ids1 = [item["item_id"] for item in page["items"]]
    ids2 = [item["item_id"] for item in second.json()["items"]]
    assert ids1 != ids2


def test_demo_wildcard_keyword_returns_items(client: TestClient) -> None:
    starred = client.get("/api/search", params={"source": "demo", "q": "*", "hours": 6, "max_bids": 5})
    assert starred.status_code == 200
    assert starred.json()["items"]
    blank = client.get("/api/search", params={"source": "demo", "q": "", "hours": 6, "max_bids": 5})
    assert blank.status_code == 200
    assert blank.json()["items"]


def test_demo_search_returns_items_and_highlights(client: TestClient) -> None:
    response = client.get("/api/search", params={"source": "demo"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["source"] == "demo"
    assert payload["items"]
    highlights = payload["highlights"]
    assert isinstance(highlights, dict)
    for key in ("off_hours", "typos", "zero_bids", "ending_soon"):
        assert key in highlights
        assert isinstance(highlights[key], int)


def test_max_bids_zero_filters_out_bid_items(client: TestClient) -> None:
    response = client.get("/api/search", params={"source": "demo", "max_bids": 0})
    assert response.status_code == 200
    items = response.json()["items"]
    assert items
    assert all(item["bid_count"] == 0 for item in items)


def test_hours_one_only_short_remaining(client: TestClient) -> None:
    response = client.get("/api/search", params={"source": "demo", "hours": 1})
    assert response.status_code == 200
    items = response.json()["items"]
    assert items
    assert all(0 < item["seconds_remaining"] <= 3600 for item in items)


def test_demo_search_includes_typo_highlights(client: TestClient) -> None:
    response = client.get("/api/search", params={"source": "demo", "hours": 72, "max_bids": 5})
    assert response.status_code == 200
    payload = response.json()
    titles = " ".join(item["title"] for item in payload["items"])
    assert "Playstatoin" in titles or "Nikie" in titles or "Samung" in titles
    assert payload["highlights"]["typos"] >= 1


def test_watchlist_round_trip(client: TestClient) -> None:
    body = {
        "item_id": "v1|999888777|0",
        "title": "Test watchlist pin",
        "url": "https://www.ebay.co.uk/itm/999888777",
        "notes": "keep an eye",
    }
    try:
        created = client.post("/api/watchlist", json=body)
        assert created.status_code == 200
        listed = client.get("/api/watchlist")
        assert listed.status_code == 200
        ids = [row["item_id"] for row in listed.json()["items"]]
        assert body["item_id"] in ids
        deleted = client.delete(f"/api/watchlist/{body['item_id']}")
        assert deleted.status_code == 200
        remaining = client.get("/api/watchlist")
        ids_after = [row["item_id"] for row in remaining.json()["items"]]
        assert body["item_id"] not in ids_after
    finally:
        client.delete(f"/api/watchlist/{body['item_id']}")
