"""JSON-file watchlist persistence."""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path

from app.models import WatchlistBody, WatchlistEntry

ROOT = Path(__file__).resolve().parent.parent
WATCHLIST_PATH = ROOT / "data" / "watchlist.json"
_lock = threading.Lock()


def _load() -> list[dict]:
    if not WATCHLIST_PATH.exists():
        return []
    try:
        payload = json.loads(WATCHLIST_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if isinstance(payload, list):
        return [row for row in payload if isinstance(row, dict)]
    if isinstance(payload, dict) and isinstance(payload.get("items"), list):
        return [row for row in payload["items"] if isinstance(row, dict)]
    return []


def _save(rows: list[dict]) -> None:
    WATCHLIST_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = WATCHLIST_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
    tmp.replace(WATCHLIST_PATH)


def list_items() -> list[WatchlistEntry]:
    with _lock:
        return [WatchlistEntry.model_validate(row) for row in _load()]


def add(body: WatchlistBody) -> WatchlistEntry:
    with _lock:
        rows = _load()
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        for row in rows:
            if row.get("item_id") == body.item_id:
                row["title"] = body.title
                row["url"] = body.url
                row["notes"] = body.notes
                row.setdefault("pinned_at", now)
                _save(rows)
                return WatchlistEntry.model_validate(row)
        entry = WatchlistEntry(
            item_id=body.item_id,
            title=body.title,
            url=body.url,
            notes=body.notes,
            pinned_at=now,
        )
        rows.append(entry.model_dump())
        _save(rows)
        return entry


def remove(item_id: str) -> bool:
    with _lock:
        rows = _load()
        kept = [row for row in rows if row.get("item_id") != item_id]
        if len(kept) == len(rows):
            return False
        _save(kept)
        return True
