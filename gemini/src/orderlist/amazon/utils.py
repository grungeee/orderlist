"""Shared helpers for interacting with Amazon HTML flows."""

from __future__ import annotations

from typing import Optional
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

CONTINUE_KEYWORDS = ("continue shopping", "weiter einkaufen", "weiter shoppen")


def maybe_follow_continue_shopping(client: httpx.Client, response: httpx.Response) -> httpx.Response:
    """Submit the Continue Shopping action when Amazon interstitials appear."""

    soup = BeautifulSoup(response.text, "lxml")
    action = _locate_continue_action(soup, response.url)
    if action is None:
        return response

    method, target_url, payload = action
    if method == "post":
        next_response = client.post(target_url, data=payload or {})
    else:
        next_response = client.get(target_url, params=payload or {})

    next_response.raise_for_status()
    return next_response


def _locate_continue_action(
    soup: BeautifulSoup, base_url: str
) -> Optional[tuple[str, str, dict[str, str] | None]]:
    candidates = soup.find_all(
        lambda tag: tag.name in {"button", "input", "a", "span", "div"}
        and _contains_continue_keyword(tag)
    )
    if not candidates:
        return None

    for candidate in candidates:
        form = candidate if candidate.name == "form" else candidate.find_parent("form")
        if form is not None:
            action = urljoin(str(base_url), form.get("action") or str(base_url))
            method = (form.get("method") or "get").lower()
            payload: dict[str, str] = {}
            for field in form.find_all("input"):
                name = field.get("name")
                if not name:
                    continue
                payload[name] = field.get("value", "")
            submit_name = candidate.get("name")
            submit_value = candidate.get("value") or candidate.get_text(strip=True)
            if submit_name and submit_value is not None:
                payload.setdefault(submit_name, submit_value)
            return method, action, payload

        href = candidate.get("href")
        if href:
            return "get", urljoin(str(base_url), href), None

    return None


def _contains_continue_keyword(tag) -> bool:
    text = (tag.get_text(" ", strip=True) or "").lower()
    value = (tag.get("value") or "").lower()
    combined = " ".join(part for part in (text, value) if part)
    if not combined:
        return False
    return any(keyword in combined for keyword in CONTINUE_KEYWORDS)
