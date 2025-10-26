from orderlist.config import load_config


def test_load_config_defaults(monkeypatch):
    monkeypatch.delenv("NOTION_TOKEN", raising=False)
    monkeypatch.delenv("NOTION_DATABASE_ID", raising=False)
    monkeypatch.setenv("AMAZON_REQUEST_TIMEOUT", "12")
    monkeypatch.setenv("EVENT_WEBHOOK_URL", "https://example.com/hook")

    config = load_config()

    assert config.notion is None
    assert config.amazon.request_timeout == 12.0
    assert config.event_webhook_url == "https://example.com/hook"
