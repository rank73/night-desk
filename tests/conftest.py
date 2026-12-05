from __future__ import annotations

import os
from pathlib import Path

os.environ["EBAY_CLIENT_ID"] = ""
os.environ["EBAY_CLIENT_SECRET"] = ""

import pytest
from fastapi.testclient import TestClient

from app import ebay_client as ebay_client_mod
from app import watchlist as watchlist_mod
from app.main import app

ebay_client_mod._client = None


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    watchlist_mod.WATCHLIST_PATH = tmp_path / "watchlist.json"
    ebay_client_mod._client = ebay_client_mod.EbayClient("", "")
    return TestClient(app)
