from __future__ import annotations

import ipaddress
import os
import socket
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from playwright.async_api import async_playwright


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_BROWSERS_PATH = PROJECT_ROOT / ".playwright-browsers"


@dataclass(frozen=True)
class BrowserCapture:
    url: str
    final_url: str
    title: str
    screenshot_path: Path
    viewport_width: int
    viewport_height: int
    full_page: bool


class UrlPolicyError(ValueError):
    """Raised when a URL is outside the agent's allowed navigation policy."""


def validate_url(url: str, allow_private_network: bool = False) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise UrlPolicyError("Only http:// and https:// URLs are allowed.")
    if not parsed.hostname:
        raise UrlPolicyError("URL must include a hostname.")
    if allow_private_network:
        return

    host = parsed.hostname
    if host in {"localhost"} or host.endswith(".localhost"):
        raise UrlPolicyError("Localhost URLs require --allow-private-network.")

    try:
        addresses = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise UrlPolicyError(f"Could not resolve host: {host}") from exc

    for address in addresses:
        ip = ipaddress.ip_address(address[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise UrlPolicyError(
                "Private, loopback, link-local, and reserved IPs require "
                "--allow-private-network."
            )


async def capture_page(
    url: str,
    output_path: Path,
    *,
    allow_private_network: bool = False,
    profile_dir: Path | None = None,
    headless: bool = True,
    full_page: bool = False,
    wait_until: str = "networkidle",
    timeout_ms: int = 30_000,
    settle_ms: int = 1_000,
    viewport_width: int = 1440,
    viewport_height: int = 1200,
) -> BrowserCapture:
    validate_url(url, allow_private_network=allow_private_network)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(DEFAULT_BROWSERS_PATH))

    async with async_playwright() as p:
        browser = None
        if profile_dir is not None:
            profile_dir.mkdir(parents=True, exist_ok=True)
            context = await p.chromium.launch_persistent_context(
                user_data_dir=str(profile_dir),
                headless=headless,
                viewport={"width": viewport_width, "height": viewport_height},
                device_scale_factor=1,
            )
        else:
            browser = await p.chromium.launch(headless=headless)
            context = await browser.new_context(
                viewport={"width": viewport_width, "height": viewport_height},
                device_scale_factor=1,
            )
        page = context.pages[0] if context.pages else await context.new_page()
        try:
            await page.goto(url, wait_until=wait_until, timeout=timeout_ms)
            if settle_ms > 0:
                await page.wait_for_timeout(settle_ms)
            title = await page.title()
            await page.screenshot(path=str(output_path), full_page=full_page)
            final_url = page.url
        finally:
            await context.close()
            if browser is not None:
                await browser.close()

    return BrowserCapture(
        url=url,
        final_url=final_url,
        title=title,
        screenshot_path=output_path,
        viewport_width=viewport_width,
        viewport_height=viewport_height,
        full_page=full_page,
    )
