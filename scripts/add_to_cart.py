#!/usr/bin/env python
"""Add products from parts.csv to the Amazon cart using an existing browser session."""

from __future__ import annotations

import argparse
import json
import random
from http.cookies import SimpleCookie
from pathlib import Path
from typing import Iterable
from time import sleep

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from orderlist.cart import AmazonCartClient
from orderlist.cli import _load_requests, parse_delay_range
from orderlist.config import load_config
from orderlist.models import ProductRequest

console = Console()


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


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Add products from parts.csv into the Amazon cart.")
    parser.add_argument(
        "--csv-path",
        type=Path,
        default=Path("parts.csv"),
        help="Path to the parts CSV file (default: parts.csv).",
    )
    parser.add_argument(
        "--cookie-header",
        help="Raw Cookie header copied from an authenticated Amazon browser session.",
    )
    parser.add_argument(
        "--cookies",
        type=Path,
        help="Path to a file containing the Cookie header string (first line is used).",
    )
    parser.add_argument(
        "--delay",
        help=(
            "Delay between add-to-cart requests in milliseconds as 'min,max'. "
            "Defaults to 2000 ms when omitted."
        ),
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    try:
        delay_range_ms = parse_delay_range(args.delay, (2000, 2000))
    except ValueError as exc:
        console.print(f"[red]{exc}[/]")
        raise SystemExit(1) from exc
    cookie_header = _load_cookie_header(args)
    if not cookie_header:
        console.print(
            "[red]A Cookie header is required[/]. Use --cookie-header or --cookies to provide it."
        )
        raise SystemExit(2)

    cookies = _parse_cookie_header(cookie_header)

    config = load_config()
    requests, _ = _load_requests(args.csv_path)
    if not requests:
        console.print(f"[yellow]No products found in[/] {args.csv_path}")
        return

    logger = ProgressLogger(console)
    client = AmazonCartClient(config.amazon, cookies, reporter=logger.report_step)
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

    _print_summary(results)


def _load_cookie_header(args: argparse.Namespace) -> str | None:
    if args.cookie_header:
        return _normalize_cookie_source(args.cookie_header)
    if args.cookies:
        content = args.cookies.read_text(encoding="utf-8")
        return _normalize_cookie_source(content)
    return None


def _normalize_cookie_source(raw: str) -> str | None:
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
            items: Iterable[dict[str, str]] = []
            if isinstance(data, dict):
                items = [data]
            elif isinstance(data, list):
                items = data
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


def _print_summary(results):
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


def _sleep_with_delay(delay_range_ms: tuple[int, int]) -> None:
    low, high = delay_range_ms
    if high <= 0:
        return

    wait_ms = random.uniform(low, high)
    if wait_ms <= 0:
        return

    sleep(wait_ms / 1000.0)


if __name__ == "__main__":
    main()
