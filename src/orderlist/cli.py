"""CLI entrypoint for the order automation toolkit."""

from __future__ import annotations

import argparse
import csv
import json
import random
import sys
from decimal import Decimal, InvalidOperation
from datetime import datetime, timedelta, date, timezone
from pathlib import Path
from http.cookies import SimpleCookie
from time import sleep
from typing import Iterable, List, Optional
import re
from urllib.parse import urlparse

import httpx
from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from orderlist.cart import AmazonCartClient
from orderlist.config import load_config
from orderlist.models import ProductQuote, ProductRequest
from orderlist.notion.client import sync_products
from orderlist.scrapers.amazon import AmazonScraper
from orderlist.wishlist import WishlistItem, fetch_wishlist_items

console = Console()
stderr_console = Console(stderr=True)

DEFAULT_FETCH_DELAY_RANGE_MS = (500, 500)
DEFAULT_CART_DELAY_RANGE_MS = (2000, 2000)


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Fetch prices and sync order data.")
    parser.add_argument(
        "csv_path",
        nargs="?",
        default=Path("parts.csv"),
        type=Path,
        help="Path to the parts CSV list (default: parts.csv).",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="Path to write the generated parts CSV. Use '-' to skip writing.",
    )
    parser.add_argument(
        "--push-to-notion",
        action="store_true",
        help="Push the scraped results to Notion when credentials are configured.",
    )
    parser.add_argument(
        "--notify-webhook",
        action="store_true",
        help="Send results to the webhook defined in EVENT_WEBHOOK_URL.",
    )
    parser.add_argument(
        "--wishlist",
        help="Amazon wishlist URL to convert into parts.csv format (outputs to stdout unless --output is provided).",
    )
    parser.add_argument(
        "--single-url",
        help="Fetch only this Amazon product URL (skips CSV/wishlist processing).",
    )
    parser.add_argument(
        "--single-name",
        help="Optional display name to use with --single-url (defaults to the URL slug).",
    )
    parser.add_argument(
        "--single-qty",
        type=int,
        default=1,
        help="Order quantity when using --single-url (default: 1).",
    )
    parser.add_argument(
        "--single-items",
        type=int,
        default=1,
        help="Items quantity when using --single-url (default: 1).",
    )
    parser.add_argument(
        "--add-to-cart",
        action="store_true",
        help="Add the processed products to the Amazon cart using provided cookies.",
    )
    parser.add_argument(
        "--cookie-header",
        help="Raw Cookie header copied from an authenticated Amazon session.",
    )
    parser.add_argument(
        "--cookies",
        type=Path,
        help="Path to a file containing the Cookie header string (first non-empty line is used).",
    )
    parser.add_argument(
        "--delay",
        help=(
            "Delay between Amazon requests in milliseconds as 'min,max'. "
            "Defaults to 500 ms for scraping (2000 ms for add-to-cart) when omitted."
        ),
    )
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> None:
    args = parse_args(argv)

    if args.output and str(args.output) == "-":
        args.output = None

    try:
        fetch_delay_range_ms = parse_delay_range(
            getattr(args, "delay", None), DEFAULT_FETCH_DELAY_RANGE_MS
        )
    except ValueError as exc:
        console.print(f"[red]{exc}[/]")
        raise SystemExit(1) from exc

    cart_delay_range_ms = (
        fetch_delay_range_ms if getattr(args, "delay", None) else DEFAULT_CART_DELAY_RANGE_MS
    )

    config = load_config()

    requests: List[ProductRequest]
    cached_rows: List[dict[str, str]]

    if args.single_url:
        try:
            single_request = _single_request_from_args(
                args.single_url, args.single_name, args.single_qty, args.single_items
            )
        except ValueError as exc:
            console.print(f"[red]{exc}[/]")
            raise SystemExit(1) from exc
        requests = [single_request]
        cached_rows = []
    elif args.wishlist:
        try:
            requests = _load_requests_from_wishlist(args.wishlist, config.amazon, args.csv_path)
        except Exception as exc:
            console.print(f"[red]Failed to fetch wishlist:[/] {exc}")
            raise SystemExit(1) from exc
        cached_rows = []
    else:
        try:
            requests, cached_rows = _load_requests(args.csv_path)
        except FileNotFoundError:
            console.print(f"[red]CSV file not found:[/] {args.csv_path}")
            raise SystemExit(1) from None

    if not requests and not cached_rows:
        console.print("[yellow]No products found to process[/]")
        return

    quotes: List[ProductQuote]

    if cached_rows:
        try:
            quotes = _quotes_from_cache(cached_rows)
        except ValueError:
            console.print("[yellow]Cached prices incomplete. Re-scraping from Amazon.[/]")
            quotes = _scrape_requests(requests, config.amazon, fetch_delay_range_ms)
    else:
        quotes = _scrape_requests(requests, config.amazon, fetch_delay_range_ms)

    _render_table(quotes)

    if args.output:
        _write_output_csv(args.output, quotes)
        console.print(f"[green]Saved generated parts data to[/] {args.output}")

    if args.push_to_notion:
        if config.notion is None:
            console.print(
                "[red]Notion credentials missing. Set NOTION_TOKEN and NOTION_DATABASE_ID.[/]"
            )
            raise SystemExit(2)
        sync_products(config.notion, quotes)
        console.print("[green]Uploaded results to Notion[/]")

    if args.notify_webhook:
        if not config.event_webhook_url:
            console.print("[red]EVENT_WEBHOOK_URL is not configured.[/]")
            raise SystemExit(3)
        try:
            _send_webhook(config.event_webhook_url, quotes)
        except Exception as exc:  # pragma: no cover - network error handling
            console.print(f"[red]Webhook call failed:[/] {exc}")
            raise SystemExit(4) from exc
        console.print(f"[green]Sent payload to webhook[/] {config.event_webhook_url}")

    if args.add_to_cart:
        try:
            cookie_header = _resolve_cookie_header(args.cookie_header, args.cookies)
        except Exception as exc:
            console.print(f"[red]{exc}[/]")
            raise SystemExit(5) from exc
        _add_requests_to_cart(requests, config.amazon, cookie_header, cart_delay_range_ms)


def _scrape_requests(
    requests: Iterable[ProductRequest], amazon_config, delay_range_ms: tuple[int, int]
) -> List[ProductQuote]:
    scraper = AmazonScraper(amazon_config)
    quotes: List[ProductQuote] = []

    try:
        for item in requests:
            if "amazon." not in item.url:
                console.print(f"[yellow]Skipping non-Amazon URL:[/] {item.url}")
                continue

            display_name = _shorten_name(item.name)
            status_message = f"[cyan]Fetching[/] {display_name} (items {item.items_quantity})"
            with console.status(status_message, spinner="dots"):
                try:
                    quote = scraper.fetch(item)
                    quotes.append(quote)
                    _print_quote_panel(quote, display_name)
                except Exception as exc:  # pragma: no cover - defensive logging
                    console.print(f"[red]Failed to fetch {item.url}: {exc}[/]")
            _sleep_with_delay(delay_range_ms)
    finally:
        scraper.close()

    return quotes


def _load_requests(csv_path: Path) -> tuple[List[ProductRequest], List[dict[str, str]]]:
    requests: List[ProductRequest] = []
    cached_rows: List[dict[str, str]] = []
    cache_possible = True

    with csv_path.open("r", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        for original_row in reader:
            row = {
                _normalize_field(key): _clean_value(value) for key, value in original_row.items()
            }
            url = row.get("url")
            if not url:
                continue

            quantity_raw = (
                _get_value(row, "order_qty", "order quantity", "order qty", "qty", "quantity")
                or "1"
            )
            try:
                quantity = int(quantity_raw)
            except ValueError:
                quantity = 1
            items_raw = (
                _get_value(
                    row,
                    "items_qty",
                    "items quantity",
                    "items qty",
                    "item_qty",
                    "item quantity",
                    "items",
                )
                or "1"
            )
            try:
                items_quantity = int(items_raw)
            except ValueError:
                items_quantity = 1
            notes = row.get("notes") or None
            raw_name = row.get("name") or "Unnamed Part"

            requests.append(
                ProductRequest(
                    name=raw_name.strip(),
                    url=url.strip(),
                    quantity=quantity,
                    items_quantity=items_quantity,
                    notes=notes,
                )
            )

            if cache_possible:
                if row.get("price"):
                    cached_rows.append(row)
                else:
                    cache_possible = False

    return requests, cached_rows if cache_possible and cached_rows else []


def _load_requests_from_wishlist(
    wishlist_url: str, amazon_config, csv_path: Path | None
) -> List[ProductRequest]:
    items = fetch_wishlist_items(amazon_config, wishlist_url)
    if csv_path:
        _write_parts_csv(csv_path, items)
        console.print(f"[green]Saved wishlist items to[/] {csv_path}")

    return [
        ProductRequest(
            name=item.name,
            url=item.url,
            quantity=item.requested,
            items_quantity=1,
            notes=item.note or "wishlist",
        )
        for item in items
    ]


def _write_parts_csv(path: Path, items: Iterable["WishlistItem"]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["name", "order_qty", "items_qty", "notes", "url"])
        for item in items:
            writer.writerow([item.name, item.requested, 1, item.note or "wishlist", item.url])


class ProgressLogger:
    def __init__(self, console: Console) -> None:
        self.console = console
        self._current_title: str | None = None
        self._meta: str | None = None

    def begin_item(self, item: ProductRequest, cart_quantity: int, total_units: int) -> None:
        details = [
            f"Items Qty: {item.items_quantity}",
            f"Order Qty: {item.quantity}",
            f"Cart Qty: {cart_quantity}",
        ]
        if total_units != cart_quantity:
            details.append(f"Total Units: {total_units}")

        self._current_title = item.name
        self._meta = " | ".join(details)
        self.console.print(
            Panel(
                self._meta,
                title=f"[bold cyan]{item.name}",
                title_align="left",
                border_style="cyan",
            )
        )

    def report_step(self, message: str, style: str | None = None) -> None:
        marker = "[dim]│[/]"
        style = style or "white"
        self.console.print(f"{marker} [{style}]{message}[/]")

    def finish_item(self, status: str, error: str | None = None) -> None:
        icons = {
            "added": "[green]✔ Added to cart[/]",
            "failed": "[red]✖ Failed to add[/]",
            "unknown": "[yellow]! Check session[/]",
        }
        marker = "[dim]└[/]"
        self.console.print(f"{marker} {icons.get(status, status)}")
        if error:
            self.console.print(f"[dim]  ↳[/] [red]{error}[/]")
        self.console.print()


def _resolve_cookie_header(cookie_header: str | None, cookie_path: Path | None) -> str:
    header = _normalize_cookie_source(cookie_header)
    if header:
        return header

    if cookie_path is None:
        raise ValueError("A Cookie header is required. Use --cookie-header or --cookies.")

    if not cookie_path.exists():
        raise FileNotFoundError(f"Cookie file not found: {cookie_path}")

    content = cookie_path.read_text(encoding="utf-8")
    header = _normalize_cookie_source(content)
    if header:
        return header

    raise ValueError("Cookie file did not contain a valid Cookie header.")


def _normalize_cookie_source(raw: str | None) -> str | None:
    if raw is None:
        return None

    raw = raw.strip()
    if not raw:
        return None

    if raw.startswith("# Netscape HTTP Cookie File"):
        pairs = []
        for line in raw.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) < 7:
                continue
            name, value = parts[5], parts[6]
            if name and value:
                pairs.append(f"{name}={value}")
        return "; ".join(pairs) if pairs else None

    if raw.startswith("{") or raw.startswith("["):
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            pass
        else:
            if isinstance(data, dict):
                items: Iterable[dict[str, str]] = [data]
            elif isinstance(data, list):
                items = data
            else:
                items = []
            pairs = []
            for entry in items:
                name = entry.get("name")
                value = entry.get("value")
                if not name or value is None:
                    continue
                pairs.append(f"{name}={value}")
            if pairs:
                return "; ".join(pairs)

    lines = [line.strip(" ;") for line in raw.splitlines() if line.strip()]
    if lines:
        return "; ".join(lines)
    return None


def _parse_cookie_header(header: str) -> dict[str, str]:
    cookie = SimpleCookie()
    cookie.load(header)
    return {key: morsel.value for key, morsel in cookie.items()}


def _add_requests_to_cart(
    requests: Iterable[ProductRequest],
    amazon_config,
    cookie_header: str,
    delay_range_ms: tuple[int, int],
) -> None:
    cookies = _parse_cookie_header(cookie_header)
    if not cookies:
        raise ValueError("Cookie header did not contain any valid entries.")

    logger = ProgressLogger(console)
    client = AmazonCartClient(amazon_config, cookies, reporter=logger.report_step)
    results = []
    try:
        for item in requests:
            cart_quantity = item.quantity
            total_units = item.quantity * item.items_quantity
            logger.begin_item(item, cart_quantity, total_units)
            status = "failed"
            error: str | None = None
            try:
                success = client.add_to_cart(item, cart_quantity)
            except Exception as exc:  # pragma: no cover - network failures
                error = str(exc)
            else:
                if success:
                    status = "added"
                else:
                    status = "unknown"
                    error = "Unexpected response"

            logger.finish_item(status, error)
            results.append((status, item, cart_quantity, total_units, error))
            _sleep_with_delay(delay_range_ms)
    finally:
        client.close()

    _print_cart_summary(results)


def _print_cart_summary(
    results: Iterable[tuple[str, ProductRequest, int, int, str | None]]
) -> None:
    table = Table(title="Add to Cart Results", header_style="bold")
    table.add_column("Status")
    table.add_column("Name")
    table.add_column("Items Qty", justify="right")
    table.add_column("Order Qty", justify="right")
    table.add_column("Cart Qty", justify="right")
    table.add_column("Total Units", justify="right")
    table.add_column("Notes")

    icons = {
        "added": "[green]✔ Added[/]",
        "failed": "[red]✖ Failed[/]",
        "unknown": "[yellow]! Review[/]",
    }

    for status, item, cart_quantity, total_units, error in results:
        table.add_row(
            icons.get(status, status),
            item.name,
            str(item.items_quantity),
            str(item.quantity),
            str(cart_quantity),
            str(total_units),
            error or "",
        )

    console.print(table)


def _normalize_field(field: str | None) -> str:
    if field is None:
        return ""
    return field.strip().lower()


def _clean_value(value: str | None) -> str:
    if value is None:
        return ""
    cleaned = value.strip()
    if cleaned.startswith('"') and cleaned.endswith('"'):
        cleaned = cleaned[1:-1]
    return cleaned


def parse_delay_range(raw: str | None, default: tuple[int, int]) -> tuple[int, int]:
    """Parse a delay range expressed as milliseconds."""

    if raw is None:
        return default

    parts = [segment.strip() for segment in raw.split(",") if segment.strip()]
    if not parts:
        return default

    try:
        values = [int(part) for part in parts]
    except ValueError as exc:  # pragma: no cover - defensive parsing
        raise ValueError("Delay must contain integers in milliseconds, e.g. '500,1500'.") from exc

    if len(values) == 1:
        low = high = values[0]
    elif len(values) == 2:
        low, high = values
    else:
        raise ValueError("Delay must be a single value or 'min,max' in milliseconds.")

    if low <= 0 or high <= 0:
        raise ValueError("Delay must be greater than 0 milliseconds.")

    return low, high


def _sleep_with_delay(delay_range_ms: tuple[int, int]) -> None:
    low, high = delay_range_ms
    if high <= 0:
        return

    wait_ms = random.uniform(low, high)
    if wait_ms <= 0:
        return

    sleep(wait_ms / 1000.0)


def _get_value(row: dict[str, str], *keys: str) -> Optional[str]:
    for key in keys:
        if not key:
            continue
        value = row.get(key)
        if value:
            return value
    return None


def _shorten_name(name: str, limit: int = 78) -> str:
    compact = " ".join(name.split())
    if len(compact) <= limit:
        return compact
    return f"{compact[: limit - 1].rstrip()}…"


def _single_request_from_args(
    url: str, name: str | None, quantity: int, items_quantity: int
) -> ProductRequest:
    cleaned_url = (url or "").strip()
    if not cleaned_url:
        raise ValueError("Single fetch requires a valid --single-url")
    safe_quantity = quantity if quantity > 0 else 1
    safe_items = items_quantity if items_quantity > 0 else 1
    resolved_name = name.strip() if name else _derive_name_from_url(cleaned_url)
    return ProductRequest(
        name=resolved_name,
        url=cleaned_url,
        quantity=safe_quantity,
        items_quantity=safe_items,
        notes="single",
    )


def _derive_name_from_url(link: str) -> str:
    parsed = urlparse(link)
    parts = [segment for segment in Path(parsed.path).parts if segment and segment != "/"]
    slug = next((part for part in parts if "-" in part), parts[-1] if parts else "")
    human_readable = slug.replace("-", " ").strip()
    return human_readable or parsed.netloc or "Single Product"


def _print_quote_panel(quote: ProductQuote, display_name: str) -> None:
    price_display = _format_money(quote.price, quote.currency)
    shipping_value = _parse_money_value(quote.delivery_price)
    shipping_display = _format_shipping_display(
        quote.delivery_price, shipping_value, quote.currency, empty_fallback="Free"
    )
    delivery_display = _format_delivery_display(quote.delivery_date) or "n/a"
    available = _quote_has_delivery(quote)
    icon = "[green]✓[/]" if available else "[red]✗[/]"
    border = "green" if available else "red"
    body = (
        f"[b]Items:[/] {quote.items_quantity}\n"
        f"[b]Price:[/] {price_display}    [b]Shipping:[/] {shipping_display}\n"
        f"[b]Delivery:[/] {delivery_display}"
    )
    panel = Panel(
        body,
        title=f"{icon} {display_name}",
        title_align="left",
        border_style=border,
        box=box.ROUNDED,
        padding=(1, 2),
    )
    console.print(panel)


def _quote_has_delivery(quote: ProductQuote) -> bool:
    return bool((quote.delivery_date or "").strip())


def _render_table(quotes: Iterable[ProductQuote]) -> None:
    table = Table(title="Amazon Quotes", show_header=True, header_style="bold")
    table.add_column("Name")
    table.add_column("Items Qty", justify="right")
    table.add_column("Price")
    table.add_column("Order Qty", justify="right")
    table.add_column("Subtotal")
    table.add_column("Shipping")
    table.add_column("Total")
    table.add_column("Delivery Date")
    table.add_column("Scraped At")

    grand_total_value: Decimal | None = None
    grand_total_currency: str | None = None

    for quote in quotes:
        price_display = _format_money(quote.price, quote.currency)
        subtotal_value = quote.total_price
        subtotal_display = _format_money(subtotal_value, quote.currency)
        shipping_value = _parse_money_value(quote.delivery_price)
        shipping_display = _format_shipping_display(
            quote.delivery_price, shipping_value, quote.currency, empty_fallback="n/a"
        )
        total_value = _calculate_total(subtotal_value, shipping_value)
        total_display = _format_money(total_value, quote.currency)
        delivery_display = _format_delivery_display(quote.delivery_date)
        table.add_row(
            quote.name,
            str(quote.items_quantity),
            price_display,
            str(quote.quantity),
            subtotal_display,
            shipping_display,
            total_display,
            delivery_display or "n/a",
            quote.scraped_at.isoformat(timespec="seconds"),
        )

        if total_value is not None:
            grand_total_currency = grand_total_currency or quote.currency
            grand_total_value = total_value if grand_total_value is None else grand_total_value + total_value

    if grand_total_value is not None:
        table.add_row(
            "",
            "",
            "",
            "",
            "",
            "",
            _format_money(grand_total_value, grand_total_currency),
            "",
            "",
            style="bold",
        )

    console.print(table)


def _write_output_csv(path: Path, quotes: Iterable[ProductQuote]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        fieldnames = [
            "Name",
            "Order Qty",
            "Items Qty",
            "Price",
            "Subtotal",
            "Shipping",
            "Total",
            "Delivery Date",
            "URL",
            "Scraped At",
        ]
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()

        grand_total_value: Decimal | None = None
        grand_total_currency: str | None = None

        for quote in quotes:
            subtotal_value = quote.total_price
            subtotal_display = _format_money(subtotal_value, quote.currency)
            shipping_value = _parse_money_value(quote.delivery_price)
            shipping_display = _format_shipping_display(
                quote.delivery_price, shipping_value, quote.currency, empty_fallback=""
            )
            total_value = _calculate_total(subtotal_value, shipping_value)
            writer.writerow(
                {
                    "Name": quote.name,
                    "Order Qty": quote.quantity,
                    "Items Qty": quote.items_quantity,
                    "Price": _format_money(quote.price, quote.currency),
                    "Subtotal": subtotal_display,
                    "Shipping": shipping_display,
                    "Total": _format_money(total_value, quote.currency),
                    "Delivery Date": _format_delivery_display(quote.delivery_date),
                    "URL": quote.url,
                    "Scraped At": quote.scraped_at.isoformat(),
                }
            )

            if total_value is not None:
                grand_total_currency = grand_total_currency or quote.currency
                grand_total_value = (
                    total_value if grand_total_value is None else grand_total_value + total_value
                )

        if grand_total_value is not None:
            writer.writerow({"Total": _format_money(grand_total_value, grand_total_currency)})


def _quotes_from_cache(rows: Iterable[dict[str, str]]) -> List[ProductQuote]:
    quotes: List[ProductQuote] = []
    for row in rows:
        price_text = _get_value(row, "price")
        if not price_text:
            raise ValueError("Missing cached price")
        price_value = _parse_money_value(price_text)
        if price_value is None:
            raise ValueError("Unable to parse cached price")
        currency = _extract_currency_symbol(price_text)
        quantity = _safe_int(
            _get_value(row, "order_qty", "order quantity", "order qty", "qty", "quantity"), 1
        )
        items_quantity = _safe_int(
            _get_value(
                row,
                "items_qty",
                "items quantity",
                "items qty",
                "item_qty",
                "item quantity",
                "items",
            ),
            1,
        )
        delivery_price = _get_value(row, "shipping", "delivery_price", "delivery price")
        delivery_date = _get_value(row, "delivery_date", "delivery date")
        scraped_at = _parse_scraped_at(_get_value(row, "scraped_at", "scraped at"))
        name = _get_value(row, "name") or "Unnamed Part"
        url = _get_value(row, "url") or ""

        quotes.append(
            ProductQuote(
                name=name.strip(),
                url=url.strip(),
                price=price_value,
                currency=currency,
                quantity=quantity,
                items_quantity=items_quantity,
                delivery_price=delivery_price,
                delivery_date=delivery_date,
                scraped_at=scraped_at,
            )
        )
    return quotes


def _format_money(value: Decimal | None, currency: str | None) -> str:
    if value is None:
        return "n/a"
    amount = value.quantize(Decimal("0.01"))
    return f"{currency} {amount}" if currency else f"{amount}"


def _format_shipping_display(
    raw: str | None, shipping_value: Decimal | None, currency: str | None, *, empty_fallback: str
) -> str:
    if shipping_value is not None:
        if shipping_value == Decimal("0"):
            return "FREE"
        return _format_money(shipping_value, currency)
    return empty_fallback


def _format_csv_money(value: Decimal | None) -> str:
    if value is None:
        return ""
    return str(value.quantize(Decimal("0.01")))


MONEY_PATTERN = re.compile(r"(\d[\d.,]*)")


def _parse_money_value(text: str | None) -> Decimal | None:
    if not text:
        return None
    normalized = text.strip().lower()
    if any(keyword in normalized for keyword in ("free", "gratis", "kostenlos")):
        return Decimal("0")
    cleaned = text.replace("\xa0", " ")
    match = MONEY_PATTERN.search(cleaned)
    if not match:
        return None
    raw_value = _normalize_decimal_token(match.group(1))
    if raw_value is None:
        return None
    try:
        return Decimal(raw_value)
    except InvalidOperation:
        return None


def _normalize_decimal_token(token: str) -> str | None:
    compact = token.replace(" ", "").strip()
    if not compact:
        return None

    last_comma = compact.rfind(",")
    last_dot = compact.rfind(".")

    if last_comma != -1 and last_dot != -1:
        if last_comma > last_dot:
            decimal_sep, thousands_sep = ",", "."
        else:
            decimal_sep, thousands_sep = ".", ","
    elif last_comma != -1:
        decimal_sep, thousands_sep = ",", None
    elif last_dot != -1:
        decimal_sep, thousands_sep = ".", None
    else:
        decimal_sep = thousands_sep = None

    if thousands_sep:
        compact = compact.replace(thousands_sep, "")
    if decimal_sep and decimal_sep != ".":
        compact = compact.replace(decimal_sep, ".")

    return compact


def _extract_currency_symbol(text: str | None) -> str | None:
    if not text:
        return None
    match = MONEY_PATTERN.search(text)
    if not match:
        return None
    prefix = text[: match.start()]
    suffix = text[match.end() :]
    currency = f"{prefix}{suffix}".strip()
    return currency or None


def _safe_int(value: str | None, default: int = 1) -> int:
    if value is None:
        return default
    try:
        return int(value)
    except ValueError:
        return default


def _parse_scraped_at(value: str | None) -> datetime:
    if value:
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            pass
    return datetime.now(timezone.utc)


def _calculate_total(subtotal: Decimal | None, shipping: Decimal | None) -> Decimal | None:
    if subtotal is None and shipping is None:
        return None
    if subtotal is None:
        return shipping
    if shipping is None:
        return subtotal
    return subtotal + shipping


DATE_FORMATS_WITH_YEAR = (
    "%A, %d %B %Y",
    "%A, %d %B, %Y",
    "%d %B %Y",
    "%d %B, %Y",
    "%B %d %Y",
    "%B %d, %Y",
)
DATE_FORMATS_NO_YEAR = ("%A, %d %B", "%A %d %B", "%d %B", "%B %d")
IN_DAYS_PATTERN = re.compile(r"in\s+(\d+)\s+(?:day|days|tag|tagen)", re.IGNORECASE)
MONTH_TOKEN_MAP = str.maketrans({"ä": "a", "ö": "o", "ü": "u", "ß": "ss"})
DATE_TOKEN_PATTERN = re.compile(r"(\d{1,2})(?:\.)?\s+([A-Za-zÄÖÜäöüß\.]+)(?:[ ,]+(\d{4}))?")
MONTH_LOOKUP = {
    "january": 1,
    "jan": 1,
    "januar": 1,
    "february": 2,
    "februar": 2,
    "feb": 2,
    "march": 3,
    "mar": 3,
    "maerz": 3,
    "marz": 3,
    "april": 4,
    "apr": 4,
    "may": 5,
    "mai": 5,
    "june": 6,
    "jun": 6,
    "juli": 7,
    "july": 7,
    "jul": 7,
    "august": 8,
    "aug": 8,
    "september": 9,
    "sept": 9,
    "sep": 9,
    "october": 10,
    "oct": 10,
    "oktober": 10,
    "okt": 10,
    "november": 11,
    "nov": 11,
    "december": 12,
    "dec": 12,
    "dezember": 12,
    "dez": 12,
}


def _format_delivery_display(raw: str | None) -> str:
    if not raw:
        return "unavailable"
    parsed_date = _parse_delivery_date(raw)
    if not parsed_date:
        return raw.strip()

    today = datetime.now().date()
    delta = (parsed_date - today).days
    formatted_date = parsed_date.strftime("%d/%m/%Y")
    if delta == 0:
        prefix = "Today"
    elif delta == 1:
        prefix = "Tomorrow"
    elif delta > 1:
        prefix = f"in {delta} days"
    else:
        return formatted_date
    return f"{prefix} {formatted_date}"


def _parse_delivery_date(raw: str) -> Optional[date]:
    text = raw.strip()
    if not text:
        return None
    cleaned = re.split(r"[–—-]", text, 1)[0]
    cleaned = cleaned.replace("FREE", "").strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    cleaned = re.sub(r"^(arrives|delivery)\s+", "", cleaned, flags=re.IGNORECASE)
    cleaned = cleaned.strip(" ,")
    normalized = cleaned.lower()
    today = datetime.now().date()
    if "today" in normalized or "heute" in normalized:
        return today
    if "tomorrow" in normalized or "morgen" in normalized:
        return today + timedelta(days=1)
    if "übermorgen" in normalized or "uebermorgen" in normalized:
        return today + timedelta(days=2)
    in_days_match = IN_DAYS_PATTERN.search(normalized)
    if in_days_match:
        return today + timedelta(days=int(in_days_match.group(1)))

    token_match = DATE_TOKEN_PATTERN.search(cleaned)
    if token_match:
        day = int(token_match.group(1))
        month_token = token_match.group(2).strip(".").translate(MONTH_TOKEN_MAP).lower()
        year_str = token_match.group(3)
        month = MONTH_LOOKUP.get(month_token)
        if month:
            year = int(year_str) if year_str else today.year
            try:
                candidate = date(year, month, day)
            except ValueError:
                candidate = None
            if candidate:
                if not year_str and candidate < today:
                    candidate = date(year + 1, month, day)
                return candidate

    for fmt in DATE_FORMATS_WITH_YEAR:
        try:
            return datetime.strptime(cleaned, fmt).date()
        except ValueError:
            continue

    current_year = today.year
    for fmt in DATE_FORMATS_NO_YEAR:
        try:
            candidate = datetime.strptime(cleaned, fmt).replace(year=current_year).date()
            if candidate < today:
                candidate = candidate.replace(year=current_year + 1)
            return candidate
        except ValueError:
            continue

    return None


def _send_webhook(url: str, quotes: Iterable[ProductQuote]) -> None:
    items = list(quotes)
    payload = {
        "vendor": "amazon",
        "count": len(items),
        "products": [
            {
                "name": quote.name,
                "url": quote.url,
                "items_quantity": quote.items_quantity,
                "order_quantity": quote.quantity,
                "price": _format_csv_money(quote.price),
                "currency": quote.currency,
                "total_price": _format_csv_money(quote.total_price),
                "delivery_price": quote.delivery_price,
                "delivery_date": quote.delivery_date,
                "scraped_at": quote.scraped_at.isoformat(),
            }
            for quote in items
        ],
    }
    with httpx.Client(timeout=10) as client:
        response = client.post(url, json=payload)
        response.raise_for_status()


if __name__ == "__main__":
    main(sys.argv[1:])
