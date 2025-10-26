"""Helpers for syncing data into Notion."""

from __future__ import annotations

from decimal import Decimal
from typing import Iterable

from notion_client import Client

from orderlist.config import NotionConfig
from orderlist.models import ProductQuote


def sync_products(config: NotionConfig, products: Iterable[ProductQuote]) -> None:
    """Upsert product quotes into the configured Notion database."""

    client = Client(auth=config.token)

    for product in products:
        payload = _build_payload(config.database_id, product)
        client.pages.create(**payload)


def _build_payload(database_id: str, product: ProductQuote) -> dict:
    """Construct a Notion API payload for the given product."""

    price_text = _format_decimal(product.price, product.currency)
    total_price_text = _format_decimal(product.total_price, product.currency)

    properties = {
        "Name": {"title": [{"text": {"content": product.name}}]},
        "URL": {"url": product.url},
        "Order Qty": {"number": product.quantity},
        "Items Qty": {"number": product.items_quantity},
        "Price": {"rich_text": [{"text": {"content": price_text}}]},
        "Total": {"rich_text": [{"text": {"content": total_price_text}}]},
        "Delivery Price": {
            "rich_text": [{"text": {"content": product.delivery_price}}]
            if product.delivery_price
            else []
        },
        "Delivery Date": {
            "rich_text": [{"text": {"content": product.delivery_date}}]
            if product.delivery_date
            else []
        },
        "Scraped At": {"date": {"start": product.scraped_at.isoformat()}},
    }

    return {
        "parent": {"database_id": database_id},
        "properties": properties,
    }


def _format_decimal(value: Decimal | None, currency: str | None) -> str:
    if value is None:
        return "n/a"
    prefix = f"{currency} " if currency else ""
    return f"{prefix}{value.quantize(Decimal('0.01'))}"
