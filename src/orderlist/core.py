
from __future__ import annotations

import csv
import random
from pathlib import Path
from time import sleep
from typing import Iterable, List, Optional

from rich.console import Console

from orderlist.models import ProductQuote, ProductRequest
from orderlist.scrapers.amazon import AmazonScraper


console = Console()


import concurrent.futures

def scrape_requests(
    requests: Iterable[ProductRequest],
    amazon_config,
    delay_range_ms: tuple[int, int],
    progress_callback: Optional[callable] = None,
    stop_event: Optional[threading.Event] = None,
    max_workers: int = 4,
) -> List[ProductQuote]:
    scraper = AmazonScraper(amazon_config)
    quotes: List[ProductQuote] = []
    total_requests = len(list(requests))

    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {
            executor.submit(scraper.fetch, item): item for item in requests
        }
        for i, future in enumerate(concurrent.futures.as_completed(futures)):
            if stop_event and stop_event.is_set():
                break

            if progress_callback:
                progress_callback(i, total_requests)

            item = futures[future]
            try:
                quote = future.result()
                quotes.append(quote)
            except Exception as exc:
                console.print(f"[red]Failed to fetch {item.url}: {exc}[/]")
            _sleep_with_delay(delay_range_ms)

    return quotes


def load_requests(csv_path: Path) -> tuple[List[ProductRequest], List[dict[str, str]]]:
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


def _sleep_with_delay(delay_range_ms: tuple[int, int]) -> None:
    low, high = delay_range_ms
    if high <= 0:
        return

    wait_ms = random.uniform(low, high)
    if wait_ms <= 0:
        return

    sleep(wait_ms / 1000.0)
