"""Helpers for turning Amazon wishlists into parts.csv rows."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from typing import Iterable
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from orderlist.config import AmazonScraperConfig


@dataclass(slots=True)
class WishlistItem:
    """Representation of a wishlist entry."""

    name: str
    url: str
    requested: int
    note: str | None = None


def fetch_wishlist_items(
    config: AmazonScraperConfig, wishlist_url: str
) -> tuple[str | None, list[WishlistItem]]:
    """Fetch all wishlist items available from the shared URL."""

    parsed = urlparse(wishlist_url)
    if not parsed.scheme or not parsed.netloc:
        raise ValueError("Wishlist URL must include scheme (https://) and hostname.")
    base_url = f"{parsed.scheme}://{parsed.netloc}"

    items: list[WishlistItem] = []
    seen_ids: set[str] = set()
    visited_pages: set[str] = set()
    list_name: str | None = None

    headers = {"user-agent": config.user_agent}
    with httpx.Client(timeout=config.request_timeout, follow_redirects=True, headers=headers) as client:
        next_url: str | None = wishlist_url
        while next_url:
            visited_pages.add(next_url)
            extra_headers = {"x-requested-with": "XMLHttpRequest"} if "/hz/wishlist/slv/items" in next_url else None
            response = client.get(next_url, headers=extra_headers)
            response.raise_for_status()

            html_text = response.text
            soup = BeautifulSoup(html_text, "lxml")
            if list_name is None:
                list_name = _extract_list_name(soup)
            items.extend(_parse_wishlist_items(soup, base_url, seen_ids))

            next_fragment = _extract_show_more_url(html_text)
            if not next_fragment:
                break
            absolute_next = urljoin(base_url, next_fragment)
            if absolute_next in visited_pages:
                break
            next_url = absolute_next

    return list_name, items


def _parse_wishlist_items(
    soup: BeautifulSoup, base_url: str, seen_ids: set[str]
) -> Iterable[WishlistItem]:
    parsed_items: list[WishlistItem] = []

    for li in soup.select("li[data-itemid]"):
        item_id = li.get("data-itemid")
        if not item_id or item_id in seen_ids:
            continue

        link = li.select_one("a[id^=itemName_]")
        if link is None:
            continue

        href = link.get("href")
        if not href:
            continue

        name = link.get_text(" ", strip=True)
        if not name:
            continue

        url = urljoin(base_url, html.unescape(href))
        requested = _extract_requested(li, item_id)
        note = _extract_comment(li, item_id)

        parsed_items.append(
            WishlistItem(
                name=name,
                url=url,
                requested=requested,
                note=note or None,
            )
        )
        seen_ids.add(item_id)

    return parsed_items


def _extract_list_name(soup: BeautifulSoup) -> str | None:
    selectors = [
        "#profile-list-name",
        "h1#wishlist-name",
        "h1.profile-list-name",
        "div#wl-lists-list .a-size-extra-large",
        "#wl-list-info h1",
    ]
    for selector in selectors:
        node = soup.select_one(selector)
        if node:
            text = node.get_text(" ", strip=True)
            if text:
                return html.unescape(text)

    title = soup.select_one("title")
    if title and title.string:
        raw = html.unescape(title.string.strip())
        if raw:
            match = re.search(r"[:|-]\s*(.+)$", raw)
            if match:
                return match.group(1).strip()
            return raw
    return None


def _extract_requested(li, item_id: str) -> int:
    target = li.select_one(f"#itemRequested_{item_id}") or li.select_one("[data-quantity-requested]")
    if target:
        text = target.get_text(" ", strip=True)
    else:
        text = li.get("data-quantity", "")
    match = re.search(r"\d+", text or "")
    if match:
        try:
            return int(match.group())
        except ValueError:
            pass
    return 1


def _extract_comment(li, item_id: str) -> str:
    comment = li.select_one(f"#itemComment_{item_id}")
    if comment:
        text = comment.get_text(" ", strip=True)
        if text:
            return text
    return ""


SHOW_MORE_PATTERN = re.compile(r'"showMoreUrl":"([^"]+)"')
SHOW_MORE_INPUT_PATTERN = re.compile(r'class="showMoreUrl"[^>]*value="([^"]+)"')


def _extract_show_more_url(html_text: str) -> str | None:
    match = SHOW_MORE_PATTERN.search(html_text)
    if not match:
        match = SHOW_MORE_INPUT_PATTERN.search(html_text)
    if not match:
        return None
    fragment = match.group(1)
    fragment = fragment.replace("\\/", "/")
    return html.unescape(fragment)
