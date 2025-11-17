#!/usr/bin/env python
"""Fetch the display name and item count for an Amazon wishlist."""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

from orderlist.wishlist_summary import WishlistSummary, summarize_wishlist


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", help="Amazon wishlist (or idea list) URL")
    parser.add_argument(
        "--export",
        type=Path,
        help="Optional path to write the fetched items as CSV (header: name,order_qty,items_qty,notes,url)",
    )
    args = parser.parse_args()

    summary = summarize_wishlist(args.url)

    print(f"Wishlist: {summary.display_name}")
    print(f"Items: {summary.item_count}")

    if args.export:
        _write_csv(args.export, summary)
        print(f"Wrote CSV snapshot to {args.export.resolve()}")


def _write_csv(target: Path, summary: WishlistSummary) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["name", "order_qty", "items_qty", "notes", "url"])
        for item in summary.items:
            writer.writerow([item.name, item.requested, 1, item.note or "wishlist", item.url])


if __name__ == "__main__":
    main()
