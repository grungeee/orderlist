"""CLI helpers for fetching Amazon cookies from local browsers."""

from __future__ import annotations

import argparse
import json
from http.cookiejar import CookieJar
from pathlib import Path
from typing import Iterable, List, Optional
import shutil

from rich.console import Console

console = Console()

SUPPORTED_BROWSERS = [
    "chrome",
    "chromium",
    "brave",
    "edge",
    "opera",
    "opera_gx",
    "vivaldi",
    "firefox",
    "librewolf",
    "safari",
    "zen",
    "zen-browser",
]
BROWSER_ALIASES = {
    "zen-browser": "zen",
}


def main(argv: List[str] | None = None) -> None:
    args = _parse_args(argv)
    jar = _load_cookie_jar(args.browser, args.domain, args.profile)
    if jar is None:
        raise SystemExit(2)

    cookies = [
        {"name": cookie.name, "value": cookie.value, "domain": cookie.domain}
        for cookie in jar
    ]
    if not cookies:
        console.print(
            f"[yellow]No cookies found for domain[/] {args.domain}. "
            "Ensure you are logged in to Amazon in that browser."
        )
        return

    if args.format == "json":
        console.print(json.dumps(cookies, indent=2))
    else:
        header = _cookies_to_header(cookies)
        console.print(header)


def _parse_args(argv: List[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Dump Amazon cookies from a browser profile.")
    choices = sorted(set(SUPPORTED_BROWSERS) | set(BROWSER_ALIASES.keys()))
    parser.add_argument(
        "--browser",
        choices=choices,
        default="chrome",
        help="Browser to read cookies from (default: chrome).",
    )
    parser.add_argument(
        "--domain",
        default="amazon.de",
        help="Domain to filter cookies for (default: amazon.de).",
    )
    parser.add_argument(
        "--profile",
        help="Optional browser profile name (depends on browser).",
    )
    parser.add_argument(
        "--format",
        choices=["header", "json"],
        default="header",
        help="Output format: single Cookie header string or JSON (default: header).",
    )
    return parser.parse_args(argv)


def _load_cookie_jar(browser: str, domain: str, profile: str | None) -> CookieJar | None:
    try:
        import browser_cookie3 as bc
    except ImportError:  # pragma: no cover - dependency missing in runtime env
        console.print(
            "[red]browser-cookie3 is not installed.[/] Run `pip install browser-cookie3`"
        )
        return None

    target = BROWSER_ALIASES.get(browser, browser)
    if target == "zen":
        return _load_zen_cookie_jar(bc, domain, profile)

    loader = getattr(bc, target)
    kwargs: dict[str, object] = {"domain_name": domain}
    if profile:
        kwargs["profile"] = profile

    try:
        jar = loader(**kwargs)
    except Exception as exc:  # pragma: no cover - OS/permission specific
        console.print(f"[red]Failed to read cookies:[/] {exc}")
        return None

    return jar


def _cookies_to_header(cookies: Iterable[dict[str, str]]) -> str:
    parts = []
    for cookie in cookies:
        parts.append(f"{cookie['name']}={cookie['value']}")
    return "; ".join(parts)


def _load_zen_cookie_jar(bc, domain: str, profile: str | None) -> CookieJar | None:
    cookie_file = _find_zen_cookie_file(profile)
    if cookie_file is None:
        console.print(
            "[red]Could not locate a Zen Browser profile.[/] "
            "Pass --profile explicitly or ensure Zen has been launched at least once."
        )
        return None

    try:
        return bc.Firefox(cookie_file=str(cookie_file), domain_name=domain).load()
    except Exception as exc:  # pragma: no cover - OS/permission specific
        console.print(f"[red]Failed to read Zen cookies:[/] {exc}")
        return None


def _find_zen_cookie_file(profile: str | None) -> Optional[Path]:
    zen_exec = shutil.which("zen-browser")
    search_roots = [
        Path.home() / ".zen",
        Path.home() / ".config/zen",
        Path.home() / ".local/share/zen",
        Path.home() / ".var/app/zen.browser/data/zen",
    ]

    if zen_exec:
        resolved = Path(zen_exec).resolve()
        search_roots.append(resolved.parent.parent / "share/zen")
        search_roots.append(resolved.parent.parent / "lib/zen")
    else:
        console.print(
            "[yellow]Warning:[/] `zen-browser` binary not found via `which`. "
            "Proceeding with default profile locations."
        )

    patterns = []
    if profile:
        patterns.append(f"**/{profile}/cookies.sqlite")
    patterns.append("**/cookies.sqlite")

    for root in search_roots:
        if not root.exists():
            continue
        for pattern in patterns:
            for match in root.glob(pattern):
                if match.is_file():
                    return match

    return None


if __name__ == "__main__":  # pragma: no cover - manual execution path
    main()
