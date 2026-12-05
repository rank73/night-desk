"""Pull the live ebay.co.uk category tree into app/data/categories_gb.json."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.categories import get_tree, refresh_from_ebay


def main() -> None:
    refresh_from_ebay()
    tree = get_tree(None)
    print(
        f"Saved {tree.get('node_count')} categories "
        f"(tree {tree.get('category_tree_id')} v{tree.get('category_tree_version')})"
    )


if __name__ == "__main__":
    main()
