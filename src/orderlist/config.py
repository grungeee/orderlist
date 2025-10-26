"""Application configuration helpers."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional

from dotenv import load_dotenv

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36"
)


@dataclass(frozen=True)
class NotionConfig:
    """Configuration required to interact with the Notion API."""

    token: str
    database_id: str


@dataclass(frozen=True)
class AmazonScraperConfig:
    """Configuration for Amazon requests."""

    marketplace: str = "amazon.de"
    user_agent: str = DEFAULT_USER_AGENT
    request_timeout: float = 10.0


@dataclass(frozen=True)
class AppConfig:
    """Top-level configuration for the CLI tool."""

    notion: Optional[NotionConfig]
    amazon: AmazonScraperConfig
    event_webhook_url: Optional[str]


def load_config() -> AppConfig:
    """Load configuration from environment variables."""

    load_dotenv()

    notion_token = os.getenv("NOTION_TOKEN")
    notion_db = os.getenv("NOTION_DATABASE_ID")
    notion_config = (
        NotionConfig(token=notion_token, database_id=notion_db)
        if notion_token and notion_db
        else None
    )

    amazon_config = AmazonScraperConfig(
        marketplace=os.getenv("AMAZON_MARKETPLACE", "amazon.de"),
        user_agent=os.getenv("AMAZON_USER_AGENT", DEFAULT_USER_AGENT),
        request_timeout=float(os.getenv("AMAZON_REQUEST_TIMEOUT", "10")),
    )

    return AppConfig(
        notion=notion_config,
        amazon=amazon_config,
        event_webhook_url=os.getenv("EVENT_WEBHOOK_URL"),
    )
