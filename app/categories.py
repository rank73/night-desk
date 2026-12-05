"""Load, filter, and refresh the ebay.co.uk category tree."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

_DATA_PATH = Path(__file__).resolve().parent / "data" / "categories_gb.json"
_CACHE: dict[str, Any] | None = None
_CACHE_MTIME: float | None = None


def _load() -> dict[str, Any]:
    global _CACHE, _CACHE_MTIME
    if not _DATA_PATH.exists():
        return {"marketplace": "EBAY_GB", "categories": []}
    mtime = _DATA_PATH.stat().st_mtime
    if _CACHE is None or _CACHE_MTIME != mtime:
        _CACHE = json.loads(_DATA_PATH.read_text(encoding="utf-8"))
        _CACHE_MTIME = mtime
    return _CACHE


def _filter_nodes(nodes: list[dict[str, Any]], needle: str) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for node in nodes:
        children = node.get("children") or []
        name = str(node.get("name") or "")
        if needle in name.lower() or needle in str(node.get("id") or ""):
            result.append(
                {
                    "id": str(node["id"]),
                    "name": name,
                    "children": children,
                }
            )
            continue
        filtered_children = _filter_nodes(children, needle)
        if filtered_children:
            result.append(
                {
                    "id": str(node["id"]),
                    "name": name,
                    "children": filtered_children,
                }
            )
    return result


def _leaves(nodes: list[dict[str, Any]], prefix: str = "") -> list[dict[str, str]]:
    result: list[dict[str, str]] = []
    for node in nodes:
        name = str(node.get("name") or "")
        path = f"{prefix} > {name}" if prefix else name
        children = node.get("children") or []
        if children:
            result.extend(_leaves(children, path))
        else:
            result.append({"id": str(node["id"]), "name": name, "path": path})
    return result


def _count(nodes: list[dict[str, Any]]) -> int:
    total = len(nodes)
    for node in nodes:
        total += _count(node.get("children") or [])
    return total


def _slim_ebay_node(node: dict[str, Any]) -> dict[str, Any]:
    cat = node.get("category") or {}
    children = [_slim_ebay_node(child) for child in (node.get("childCategoryTreeNodes") or [])]
    return {
        "id": str(cat.get("categoryId") or ""),
        "name": str(cat.get("categoryName") or ""),
        "children": children,
    }


def save_tree(payload: dict[str, Any]) -> dict[str, Any]:
    _DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    _DATA_PATH.write_text(text, encoding="utf-8")
    global _CACHE, _CACHE_MTIME
    _CACHE = payload
    _CACHE_MTIME = _DATA_PATH.stat().st_mtime
    return payload


def refresh_from_ebay() -> dict[str, Any]:
    from app.ebay_client import get_client

    raw = get_client().fetch_category_tree()
    root = raw.get("rootCategoryNode") or {}
    categories = [_slim_ebay_node(child) for child in (root.get("childCategoryTreeNodes") or [])]
    payload = {
        "marketplace": "EBAY_GB",
        "category_tree_id": str(raw.get("_tree_id") or raw.get("categoryTreeId") or ""),
        "category_tree_version": str(raw.get("categoryTreeVersion") or ""),
        "categories": categories,
    }
    return save_tree(payload)


def get_tree(q: str | None) -> dict[str, Any]:
    raw = _load()
    categories = list(raw.get("categories") or [])
    needle = (q or "").strip().lower()
    if needle:
        categories = _filter_nodes(categories, needle)
        leaves = _leaves(categories)
    else:
        leaves = []
    return {
        "marketplace": raw.get("marketplace") or "EBAY_GB",
        "category_tree_id": raw.get("category_tree_id"),
        "category_tree_version": raw.get("category_tree_version"),
        "node_count": _count(list(raw.get("categories") or [])),
        "categories": categories,
        "leaves": leaves,
    }
