from pathlib import Path

import httpx
import pytest

from orderlist.config import AmazonScraperConfig
from orderlist.models import ProductRequest
from orderlist.scrapers.amazon import AmazonScraper


FIXTURES = Path("tests/fixtures")


@pytest.mark.parametrize(
    "detail_fixture",
    ["buying_options_detail.html", "buying_options_detail_other.html"],
)
def test_fetch_uses_aod_ajax_for_buying_options(detail_fixture):
    detail_html = (FIXTURES / detail_fixture).read_text(encoding="utf-8")
    aod_html = (FIXTURES / "buying_options_aod.html").read_text(encoding="utf-8")
    requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(str(request.url))
        if request.url.path.startswith("/gp/aod/ajax"):
            return httpx.Response(200, text=aod_html)
        return httpx.Response(200, text=detail_html)

    transport = httpx.MockTransport(handler)
    config = AmazonScraperConfig(marketplace="amazon.de")
    scraper = AmazonScraper(config)
    scraper._client.close()
    scraper._client = httpx.Client(
        timeout=config.request_timeout,
        follow_redirects=True,
        headers={"user-agent": config.user_agent},
        transport=transport,
    )

    product = ProductRequest(name="Rundmuffen", url="https://www.amazon.de/dp/B079CL1N3J/")
    quote = scraper.fetch(product)

    assert quote.delivery_price == "8,95 €"
    assert quote.delivery_date == "30. Oktober - 3. November"
    assert any("aod/ajax" in url for url in requests)

    scraper.close()
