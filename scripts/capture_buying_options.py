#!/usr/bin/env python
"""Capture Amazon detail + buying options HTML for troubleshooting."""

from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import Iterable, Optional
from urllib.parse import ParseResult, parse_qsl, urljoin, urlparse, urlunparse, urlencode

import httpx
from bs4 import BeautifulSoup

from orderlist.config import load_config

BUTTON_TEXTS = (
    "see all buying options",
    "alle kaufoptionen",
    "alle kaufoptionen anzeigen",
    "alle kaufoptionen ansehen",
    "alle einkaufsoptionen",
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", help="Amazon product detail URL")
    parser.add_argument(
        "--label",
        help="Prefix for the output files (defaults to ASIN or hostname slug)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("tmp"),
        help="Directory where HTML snapshots should be stored (default: tmp/)",
    )
    parser.add_argument(
        "--offer-language",
        action="append",
        dest="offer_languages",
        default=None,
        help="Optional Amazon language codes to capture for the offer-listing page",
    )
    parser.add_argument(
        "--skip-mobile",
        action="store_true",
        help="Do not request the mobile offer-listing page",
    )
    parser.add_argument(
        "--skip-aod",
        action="store_true",
        help="Do not request the ?aod=1 detail page variant",
    )
    args = parser.parse_args()

    config = load_config()
    label = args.label or _derive_label(args.url)
    asin = _extract_asin(args.url)
    output_dir = args.output
    output_dir.mkdir(parents=True, exist_ok=True)

    client = httpx.Client(
        timeout=config.amazon.request_timeout,
        follow_redirects=True,
        headers={"user-agent": config.amazon.user_agent},
    )

    try:
        detail = client.get(args.url)
        detail.raise_for_status()
        detail_path = output_dir / f"{label}_raw.html"
        detail_path.write_text(detail.text, encoding="utf-8")
        print(f"Saved detail HTML to {detail_path}")

        soup = BeautifulSoup(detail.text, "lxml")
        offer_params = _collect_aod_params(soup)
        buying_options_href = _locate_buying_options_href(soup, str(detail.url))
        if buying_options_href:
            offer_target = buying_options_href
            print(f"Found buying options link: {offer_target}")
        else:
            offer_target = _fallback_offer_listing_url(detail.url, asin)
            if offer_target:
                print("Buying options button missing; falling back to offer-listing URL")
            else:
                print("Could not determine offer-listing URL; skipping offer capture")

        languages = args.offer_languages or ["en_GB", "de_DE"]

        if offer_target:
            _fetch_and_dump(client, offer_target, output_dir / f"{label}_offers.html")
            for lang in _dedupe(languages):
                lang_url = _with_query_params(offer_target, {"language": lang})
                suffix = lang.lower().replace("-", "_")
                _fetch_and_dump(client, lang_url, output_dir / f"{label}_offers_{suffix}.html")

        if not args.skip_aod:
            aod_url = _with_query_params(str(detail.url), {"aod": "1"})
            _fetch_and_dump(client, aod_url, output_dir / f"{label}_aod.html")
            if asin:
                ajax_url = _build_aod_ajax_url(str(detail.url), asin, offer_params, config.amazon.marketplace)
                _fetch_and_dump(client, ajax_url, output_dir / f"{label}_aod_ajax.html")

        if not args.skip_mobile and asin:
            mobile_url = f"https://{config.amazon.marketplace}/gp/aw/ol/{asin}"
            _fetch_and_dump(client, mobile_url, output_dir / f"{label}_mobile_ol.html")
    finally:
        client.close()


def _fetch_and_dump(client: httpx.Client, url: str, path: Path) -> None:
    response = client.get(url)
    try:
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:  # pragma: no cover - best-effort logging
        print(f"Warning: {url} responded with {exc.response.status_code} ({exc})")
        path.write_text(exc.response.text, encoding="utf-8")
        return
    path.write_text(response.text, encoding="utf-8")
    print(f"Saved {url} -> {path}")


def _locate_buying_options_href(soup: BeautifulSoup, base_url: str) -> Optional[str]:
    button = soup.select_one("#buybox-see-all-buying-choices a")
    if button and button.get("href"):
        return urljoin(base_url, button["href"])

    data_button = soup.select_one('[data-action="show-all-offers-display"] a')
    if data_button and data_button.get("href"):
        return urljoin(base_url, data_button["href"])

    for anchor in soup.find_all("a"):
        text = (anchor.get_text(" ", strip=True) or "").lower()
        if text and any(keyword in text for keyword in BUTTON_TEXTS):
            href = anchor.get("href")
            if href:
                return urljoin(base_url, href)
    return None


ASIN_PATTERN = re.compile(r"/(?:dp|gp/product|gp/aw/d)/(B0[0-9A-Z]{8}|[A-Z0-9]{10})")


def _extract_asin(url: str) -> Optional[str]:
    match = ASIN_PATTERN.search(url)
    if match:
        return match.group(1)
    parsed = urlparse(url)
    query = dict(parse_qsl(parsed.query))
    asin = query.get("asin")
    if asin and re.fullmatch(r"[A-Z0-9]{10}", asin.upper()):
        return asin
    return None


def _fallback_offer_listing_url(url: str | httpx.URL, asin: Optional[str]) -> Optional[str]:
    if not asin:
        return None
    parsed = urlparse(str(url))
    scheme = parsed.scheme or "https"
    host = parsed.netloc or "www.amazon.de"
    base = f"{scheme}://{host.strip('/')}"
    return f"{base}/gp/offer-listing/{asin}"


def _with_query_params(url: str, extra: dict[str, str]) -> str:
    parsed: ParseResult = urlparse(url)
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    query.update(extra)
    new_query = urlencode(query, doseq=True)
    return urlunparse(parsed._replace(query=new_query))


def _collect_aod_params(soup: BeautifulSoup) -> dict[str, str]:
    params: dict[str, str] = {}
    node = soup.select_one("#all-offers-display-params")
    if not node:
        return params
    for attr in ("m", "qid", "smid", "sr", "sourcecustomerorglistid", "sourcecustomerorglistitemid"):
        value = node.get(f"data-{attr}")
        if value:
            params[attr] = value
    return params


def _build_aod_ajax_url(detail_url: str, asin: str, params: dict[str, str], marketplace: str) -> str:
    parsed = urlparse(detail_url)
    scheme = parsed.scheme or "https"
    host = parsed.netloc or _default_host(marketplace)
    query = {"asin": asin, "pc": "dp"}
    query.update(params)
    return f"{scheme}://{host}/gp/aod/ajax?{urlencode(query)}"


def _default_host(marketplace: str) -> str:
    host = marketplace or "amazon.de"
    if not host.startswith("www."):
        host = f"www.{host}"
    return host


def _dedupe(values: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for value in values:
        if not value:
            continue
        lowered = value.lower()
        if lowered in seen:
            continue
        seen.add(lowered)
        ordered.append(value)
    return ordered


def _derive_label(url: str) -> str:
    asin = _extract_asin(url)
    if asin:
        return asin.lower()
    parsed = urlparse(url)
    slug = parsed.path.strip("/") or parsed.netloc
    slug = re.sub(r"[^a-z0-9]+", "_", slug.lower()).strip("_")
    return slug or "snapshot"


if __name__ == "__main__":
    main()
