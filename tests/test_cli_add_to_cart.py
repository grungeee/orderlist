import sys
import types
from types import SimpleNamespace

import pytest


class _DummyNotionClient:  # pragma: no cover - import stub
    def __init__(self, *_, **__):
        self.pages = SimpleNamespace(create=lambda *args, **kwargs: None)


notion_stub = types.ModuleType("notion_client")
notion_stub.Client = _DummyNotionClient
sys.modules.setdefault("notion_client", notion_stub)

import orderlist.cli as cli  # noqa: E402  # pragma: no cover - configured after stub
from orderlist.models import ProductRequest


def test_add_requests_to_cart_uses_order_quantity(monkeypatch):
    captured_calls = []

    class DummyClient:
        def __init__(self, config, cookies, reporter=None):
            self.config = config
            self.cookies = cookies
            self.reporter = reporter

        def add_to_cart(self, product, quantity):
            captured_calls.append((product, quantity))
            return True

        def close(self):
            pass

    monkeypatch.setattr(cli, "AmazonCartClient", DummyClient)
    monkeypatch.setattr(cli, "_sleep_with_delay", lambda delay: None)

    requests = [
        ProductRequest(
            name="Widget",
            url="https://example.com/widget",
            quantity=3,
            items_quantity=5,
        )
    ]

    cli._add_requests_to_cart(
        requests=requests,
        amazon_config=SimpleNamespace(),
        cookie_header="session-id=abc",
        delay_range_ms=(1, 1),
    )

    assert captured_calls == [(requests[0], 3)]
    assert captured_calls[0][0].items_quantity == 5


def test_parse_delay_range_requires_positive_delay():
    with pytest.raises(ValueError):
        cli.parse_delay_range("0", (100, 100))

    with pytest.raises(ValueError):
        cli.parse_delay_range("0,500", (100, 100))
