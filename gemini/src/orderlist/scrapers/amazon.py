"""Amazon scraping helpers.

This module keeps the logic lightweight so it can run locally without headless browsers.
Updates to Amazon markup happen frequently; expect to iterate on the CSS selectors.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Optional
import httpx
from bs4 import BeautifulSoup

from orderlist.amazon.utils import maybe_follow_continue_shopping
from orderlist.config import AmazonScraperConfig
from orderlist.models import ProductQuote, ProductRequest

PRICE_PATTERN = re.compile(r"([0-9]+[.,][0-9]{2})")
CURRENCY_SYMBOL_PATTERN = r"(?:[€$£]|(?:USD|EUR|GBP))"
DELIVERY_PRICE_PATTERN = re.compile(
    rf"(FREE|{CURRENCY_SYMBOL_PATTERN}\s?\d+(?:[.,]\d{{2}})?)", re.IGNORECASE
)
DELIVERY_BLOCK_SELECTORS: tuple[str, ...] = (
    "#mir-layout-DELIVERY_BLOCK-slot-PRIMARY_DELIVERY_MESSAGE_LARGE",
    "#deliverTo .a-color-success",
    "#deliveryMessageMirId .a-text-bold",
    "#shippingMessageInsideBuyBox_feature_div",
)
PACK_HINT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(\d+)\s*(?:stück|stücke|stueck|stk|stks?|st\.|pcs?|pieces)\b", re.IGNORECASE),
    re.compile(r"\b(?:pack|packung|bundle|satz)\s*(?:of|mit)?\s*(\d+)\b", re.IGNORECASE),
    re.compile(r"\b(\d+)\s*-\s*pack\b", re.IGNORECASE),
    re.compile(r"\b(\d+)er\s*(?:pack|satz)\b", re.IGNORECASE),
    re.compile(r"\b(\d+)\s*x\s*(?=[A-Za-zÄÖÜäöüß])", re.IGNORECASE),
    re.compile(r"\b(\d+)x(?=[A-Za-zÄÖÜäöüß])", re.IGNORECASE),
)
MAX_PACK_QUANTITY = 10000


class AmazonScraper:
    """Simple scraper for Amazon product pages."""

    def __init__(self, config: AmazonScraperConfig) -> None:
        self._config = config
        self._client = httpx.Client(
            timeout=config.request_timeout,
            follow_redirects=True,
            headers={"user-agent": config.user_agent},
        )

    def close(self) -> None:
        """Close the underlying HTTP client."""

        self._client.close()

    def fetch(self, product: ProductRequest) -> ProductQuote:
        """Fetch product details from Amazon."""

        response = self._client.get(product.url)
        response.raise_for_status()

        response = maybe_follow_continue_shopping(self._client, response)

        soup = BeautifulSoup(response.text, "lxml")

        price, currency = _extract_price(soup)
        delivery_price, delivery_date = _extract_delivery_info(soup)
        items_quantity = product.items_quantity
        if items_quantity <= 1:
            inferred = _infer_items_quantity(product, soup)
            if inferred:
                items_quantity = inferred

        return ProductQuote(
            name=product.name,
            url=product.url,
            price=price,
            currency=currency,
            quantity=product.quantity,
            items_quantity=items_quantity,
            delivery_price=delivery_price,
            delivery_date=delivery_date,
            scraped_at=datetime.now(timezone.utc),
        )


def _extract_price(soup: BeautifulSoup) -> tuple[Optional[Decimal], Optional[str]]:
    """Attempt to extract price and currency from the page."""

    price_element = soup.select_one("#corePriceDisplay_desktop_feature_div span.a-offscreen")
    if price_element is None:
        price_element = soup.select_one("span.a-price span.a-offscreen")

    text = price_element.get_text(strip=True) if price_element else ""
    if not text:
        text = _compose_price_from_fragments(soup) or ""

    if not text:
        return None, None
    match = PRICE_PATTERN.search(text)
    if not match:
        return None, None

    price_str = match.group(1).replace(".", "").replace(",", ".")
    try:
        price = Decimal(price_str)
    except InvalidOperation:
        price = None

    currency = text.replace(match.group(1), "").strip() or None

    return price, currency


def _extract_delivery_info(soup: BeautifulSoup) -> tuple[Optional[str], Optional[str]]:
    """Extract delivery price and date strings if present."""

    price: Optional[str] = None
    date: Optional[str] = None

    for selector in DELIVERY_BLOCK_SELECTORS:
        block = soup.select_one(selector)
        if not block:
            continue
        parsed_price, parsed_date = _parse_delivery_text(block.get_text(" ", strip=True))
        price = price or parsed_price
        date = date or parsed_date
        if price and date:
            break

    if not price or not date:
        tabular_delivery = _extract_tabular_buybox_row_text(soup, {"delivery", "lieferung"})
        if tabular_delivery:
            parsed_price, parsed_date = _parse_delivery_text(tabular_delivery)
            price = price or parsed_price
            date = date or parsed_date
        tabular_shipping = _extract_tabular_buybox_row_text(soup, {"shipping", "versand"})
        if tabular_shipping and not price:
            parsed_price, _ = _parse_delivery_text(tabular_shipping)
            price = price or parsed_price

    return price, date


def _parse_delivery_text(raw_text: str | None) -> tuple[Optional[str], Optional[str]]:
    if not raw_text:
        return None, None
    text = re.sub(r"\s+", " ", raw_text).strip()
    if not text:
        return None, None

    price: Optional[str] = None
    remainder = text

    match = DELIVERY_PRICE_PATTERN.search(text)
    if match:
        price = match.group(1).strip()
        remainder = text[match.end() :].strip(" ,.-")
    else:
        if text.upper().startswith("FREE"):
            price = "FREE"
            remainder = text[4:].strip(" ,.-")

    if remainder:
        cleanup = _strip_leading_tokens(remainder.strip(), ("delivery", "lieferung"))
        suffix = "on eligible first order"
        if cleanup.lower().endswith(suffix):
            cleanup = cleanup[: -len(suffix)].strip()
        date = cleanup or None
    else:
        date = None

    return price, date


TABULAR_BUYBOX_ROW_SELECTORS: tuple[str, ...] = (
    "#tabular-buybox .tabular-buybox-container",
    "#tabular-buybox .tabular-buybox-row",
)


def _extract_tabular_buybox_row_text(soup: BeautifulSoup, keywords: set[str]) -> Optional[str]:
    for selector in TABULAR_BUYBOX_ROW_SELECTORS:
        for container in soup.select(selector):
            text = container.get_text(" ", strip=True)
            lowered = text.lower()
            if any(keyword in lowered for keyword in keywords):
                return text
    return None


def _strip_leading_tokens(text: str, tokens: tuple[str, ...]) -> str:
    cleanup = text
    while cleanup:
        lowered = cleanup.lower()
        matched = False
        for token in tokens:
            if lowered.startswith(token):
                cleanup = cleanup[len(token) :].strip()
                matched = True
                break
        if not matched:
            break
    return cleanup


def _compose_price_from_fragments(soup: BeautifulSoup) -> Optional[str]:
    """Compose the price string from symbol/whole/fraction spans when offscreen text is blank."""

    container = soup.select_one("#corePriceDisplay_desktop_feature_div span.a-price")
    if container is None:
        container = soup.select_one("span.a-price")
    if container is None:
        return None

    symbol = container.select_one("span.a-price-symbol")
    whole = container.select_one("span.a-price-whole")
    fraction = container.select_one("span.a-price-fraction")

    symbol_text = symbol.get_text(strip=True) if symbol else ""
    whole_digits = re.sub(r"[^\d]", "", whole.get_text(strip=True)) if whole else ""
    fraction_digits = re.sub(r"[^\d]", "", fraction.get_text(strip=True)) if fraction else ""

    if not whole_digits:
        return None

    amount = whole_digits
    if fraction_digits:
        amount = f"{amount},{fraction_digits}"

    text_parts = [symbol_text.strip(), amount]
    combined = " ".join(part for part in text_parts if part).strip()
    return combined or None


def _infer_items_quantity(product: ProductRequest, soup: BeautifulSoup) -> Optional[int]:
    """Infer the pack size (items quantity) from common product text regions."""

    candidates: list[str] = []

    def _add_text(value: Optional[str]) -> None:
        if value:
            cleaned = value.strip()
            if cleaned:
                candidates.append(cleaned)

    _add_text(product.name)

    title = soup.select_one("#productTitle")
    if title:
        _add_text(title.get_text(" ", strip=True))

    for selector in ("#feature-bullets li", "#detailBullets_feature_div li", "#poExpander tr"):
        for node in soup.select(selector):
            _add_text(node.get_text(" ", strip=True))

    for text in candidates:
        quantity = _extract_pack_quantity(text)
        if quantity:
            return quantity
    return None


def _extract_pack_quantity(text: str) -> Optional[int]:
    """Extract pack count hints like '12 Stück' or '4er Pack' from text."""

    normalized = text.replace("\xa0", " ")
    for pattern in PACK_HINT_PATTERNS:
        match = pattern.search(normalized)
        if not match:
            continue
        for group in match.groups():
            if not group:
                continue
            quantity = _safe_int_token(group)
            if quantity:
                return quantity
    return None


def _safe_int_token(token: str) -> Optional[int]:
    cleaned = token.replace(".", "").replace(",", "").strip()
    if not cleaned:
        return None
    try:
        value = int(cleaned)
    except ValueError:
        return None
    if value <= 0 or value > MAX_PACK_QUANTITY:
        return None
    return value
