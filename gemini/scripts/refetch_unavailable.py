#!/usr/bin/env python
"""Quick helper to re-fetch Amazon items flagged as unavailable."""

from __future__ import annotations

import argparse
import csv
from pathlib import Path
from typing import Iterable, List

from rich import box
from rich.console import Console
from rich.panel import Panel

from orderlist.cli import (
    _derive_name_from_url,
    _format_delivery_display,
    _format_money,
    _format_shipping_display,
    _parse_money_value,
    _safe_int,
    _shorten_name,
)
from orderlist.config import load_config
from orderlist.models import ProductRequest
from orderlist.scrapers.amazon import AmazonScraper

console = Console()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, default=Path("parts_2.csv"), help="CSV to scan for unavailable rows")
    parser.add_argument("--limit", type=int, default=None, help="Maximum unavailable rows to refetch")
    parser.add_argument(
        "--extra-url",
        action="append",
        dest="extra_urls",
        help="Additional Amazon product URL to fetch (can be provided multiple times)",
    )
    parser.add_argument("--items", type=int, default=1, help="Items qty when using --extra-url (default: 1)")
    parser.add_argument("--order", type=int, default=1, help="Order qty when using --extra-url (default: 1)")
    args = parser.parse_args()

    config = load_config()
    requests = list(_load_unavailable_requests(args.csv))
    if args.limit:
        requests = requests[: args.limit]
    if args.extra_urls:
        for url in args.extra_urls:
            requests.append(
                ProductRequest(
                    name=_derive_name_from_url(url),
                    url=url,
                    quantity=max(1, args.order),
                    items_quantity=max(1, args.items),
                    notes="extra",
                )
            )

    if not requests:
        console.print("[yellow]No rows to fetch[/]")
        return

    scraper = AmazonScraper(config.amazon)
    try:
        for req in requests:
            console.print(f"[cyan]Fetching[/] {_shorten_name(req.name)}")
            quote = scraper.fetch(req)
            _print_panel(quote)
    finally:
        scraper.close()


def _load_unavailable_requests(path: Path) -> Iterable[ProductRequest]:
    with path.open("r", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            delivery = (row.get("Delivery Date") or "").strip().lower()
            if not delivery or delivery == "unavailable":
                url = row.get("URL") or row.get("url")
                if not url:
                    continue
                name = row.get("Name") or row.get("name") or "Unnamed"
                quantity = _safe_int(row.get("Order Qty") or row.get("order_qty"), 1)
                items_qty = _safe_int(row.get("Items Qty") or row.get("items_qty"), 1)
                yield ProductRequest(name=name, url=url, quantity=quantity, items_quantity=items_qty)


def _print_panel(quote):
    price_display = _format_money(quote.price, quote.currency)
    shipping_value = _parse_money_value(quote.delivery_price)
    shipping_display = _format_shipping_display(
        quote.delivery_price, shipping_value, quote.currency, empty_fallback="Free"
    )
    delivery_display = _format_delivery_display(quote.delivery_date) or "n/a"
    icon = "[green]✓[/]" if delivery_display.lower() != "n/a" else "[red]✗[/]"
    border = "green" if icon.startswith("[green]") else "red"
    body = (
        f"[b]Items:[/] {quote.items_quantity}    [b]Order:[/] {quote.quantity}\n"
        f"[b]Price:[/] {price_display}    [b]Shipping:[/] {shipping_display}\n"
        f"[b]Delivery:[/] {delivery_display}"
    )
    console.print(
        Panel(
            body,
            title=f"{icon} {_shorten_name(quote.name)}",
            border_style=border,
            box=box.ROUNDED,
            padding=(1, 2),
        )
    )


if __name__ == "__main__":
    main()
