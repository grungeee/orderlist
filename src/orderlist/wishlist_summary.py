"""Helpers for summarizing Amazon wishlists."""

from __future__ import annotations

from dataclasses import dataclass

from orderlist.config import AmazonScraperConfig, load_config
from orderlist.wishlist import WishlistItem, fetch_wishlist_items


@dataclass(slots=True)
class WishlistSummary:
    """Lightweight container for wishlist metadata."""

    list_name: str | None
    display_name: str
    item_count: int
    items: list[WishlistItem]


def summarize_wishlist(url: str, config: AmazonScraperConfig | None = None) -> WishlistSummary:
    """Fetch wishlist metadata and return a structured summary."""

    scraper_config = config or load_config().amazon
    list_name, items = fetch_wishlist_items(scraper_config, url)
    display_name = list_name or "(unknown wishlist name)"
    return WishlistSummary(
        list_name=list_name,
        display_name=display_name,
        item_count=len(items),
        items=items,
    )

