"""Utilities for manipulating Amazon carts."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Iterable
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup
from rich.console import Console

from orderlist.amazon.utils import maybe_follow_continue_shopping
from orderlist.config import AmazonScraperConfig
from orderlist.models import ProductRequest

LOG = logging.getLogger(__name__)
SUCCESS_KEYWORDS = ("added to cart", "zum einkaufswagen hinzugefügt", "in den einkaufswagen")
ResponseReporter = Callable[[str, str | None], None]
RESPONSE_DUMP_DIR = Path(".amazon-response-dumps")


class AmazonCartClient:
    """Minimal helper that replays product add-to-cart forms using an authenticated session."""

    def __init__(
        self, config: AmazonScraperConfig, cookies: dict[str, str], reporter: ResponseReporter | None = None
    ) -> None:
        self._client = httpx.Client(
            timeout=config.request_timeout,
            follow_redirects=True,
            headers={"user-agent": config.user_agent},
            cookies=cookies,
        )
        self._reporter = reporter

    def close(self) -> None:
        self._client.close()

    def add_to_cart(self, product: ProductRequest, quantity: int) -> bool:
        """Add the given product to the Amazon cart. Returns True on success."""

        self._report(f"Requesting product page {product.url}", "cyan")
        response = self._client.get(product.url)
        response.raise_for_status()
        self._report(
            f"Product page status {response.status_code} ({len(response.content)} bytes)", "cyan"
        )
        maybe_redirect = maybe_follow_continue_shopping(self._client, response)
        if maybe_redirect is not response:
            self._report("Detected Continue Shopping interstitial on product page", "cyan")
            response = maybe_redirect
        else:
            response = maybe_redirect

        soup = BeautifulSoup(response.text, "lxml")
        form = _find_add_to_cart_form(soup)
        if form is None:
            self._report("Unable to locate add-to-cart form on the page", "red")
            raise RuntimeError(f"Unable to locate add-to-cart form for {product.url}")

        payload = _build_form_payload(form, quantity)
        action = form.get("action") or str(response.url)
        target_url = urljoin(str(response.url), action)

        self._report(f"Submitting add-to-cart form to {target_url}", "magenta")
        submit_response = self._client.post(target_url, data=payload)
        submit_response.raise_for_status()
        self._report(
            f"Add-to-cart response status {submit_response.status_code} ({len(submit_response.content)} bytes)",
            "magenta",
        )
        final_response = maybe_follow_continue_shopping(self._client, submit_response)
        if final_response is not submit_response:
            self._report("Handled Continue Shopping interstitial after submit", "magenta")
        else:
            final_response = submit_response

        if _is_add_to_cart_success(final_response):
            self._report(f"{product.name} acknowledged as added to the cart", "green")
            return True

        dump_path = _log_unknown_response(final_response)
        self._report(
            f"Unexpected response for {product.name}. Dump saved to {dump_path}",
            "yellow",
        )
        return False

    def _report(self, message: str, style: str | None = None) -> None:
        if not self._reporter:
            return
        self._reporter(message, style)


def _find_add_to_cart_form(soup: BeautifulSoup):
    """Return the first form that looks like Amazon's add-to-cart form."""

    selectors: Iterable[str] = (
        "form#addToCart",
        "form#add-to-cart-form",
        "form[name=addToCart]",
        "form[data-action=addToCart]",
    )
    for selector in selectors:
        form = soup.select_one(selector)
        if form is not None:
            return form

    # Fallback: any form posting to cart routes.
    for form in soup.find_all("form"):
        action = form.get("action") or ""
        if "cart/add" in action or "gp/product/handle-buy" in action:
            return form

    return None


def _build_form_payload(form, quantity: int) -> dict[str, str]:
    payload: dict[str, str] = {}

    for field in form.find_all("input"):
        name = field.get("name")
        if not name:
            continue
        payload[name] = field.get("value", "")

    for key in ("quantity", "quantityBox", "addToCartQuantity", "qty"):
        if key in payload:
            payload[key] = str(quantity)
            break
    else:
        payload["quantity"] = str(quantity)

    return payload


def _is_add_to_cart_success(response: httpx.Response) -> bool:
    html = response.text
    normalized = html.lower()
    if any(keyword in normalized for keyword in SUCCESS_KEYWORDS):
        return True

    url_path = response.url.path.lower() if response.url else ""
    cart_like_segments = ("/gp/cart", "/cart/view", "/cart/", "/gp/huc", "/gp/buy/spc", "/checkout/")
    if url_path and any(segment in url_path for segment in cart_like_segments):
        return True

    soup = BeautifulSoup(html, "lxml")
    if soup.select_one("#huc-v2-order-row-confirm-text"):
        return True
    confirm = soup.select_one("[data-huc-success]")
    if confirm and confirm.get("data-huc-success") == "1":
        return True
    checkout_selectors = (
        "#checkout-primary-continue-button-id",
        "[data-testid=bottom-continue-button]",
        "form#activeCartViewForm",
        "[data-name=ActiveCartView]",
        "form[action*='proceedToCheckout']",
        "form[action*='checkout'][method]",
    )
    for selector in checkout_selectors:
        if soup.select_one(selector):
            return True

    checkout_text_markers = (
        "deliver to this address",
        "cart subtotal",
        "proceed to checkout",
    )
    if any(marker in normalized for marker in checkout_text_markers):
        return True

    return False


def _log_unknown_response(response: httpx.Response) -> Path:
    RESPONSE_DUMP_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.utcnow().strftime("%Y%m%d-%H%M%S")
    host = response.request.url.host if response.request and response.request.url else "amazon"
    content_type = response.headers.get("content-type", "").lower()
    is_html = "html" in content_type or "text" in content_type
    suffix = "html" if is_html else "bin"
    filename = f"{timestamp}-{host.replace('.', '_')}.{suffix}"
    dump_path = RESPONSE_DUMP_DIR / filename

    if is_html:
        dump_path.write_text(response.text, encoding="utf-8", errors="ignore")
    else:
        dump_path.write_bytes(response.content)

    LOG.warning(
        "Unexpected add-to-cart response for %s (status=%s). Saved to %s",
        response.request.url if response.request else "unknown",
        response.status_code,
        dump_path,
    )
    console = Console(stderr=True)
    console.print(f"[yellow]Saved unexpected Amazon response to {dump_path}[/]")
    return dump_path
