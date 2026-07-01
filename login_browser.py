from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from playwright.async_api import async_playwright  # noqa: E402


DEFAULT_URL = "https://www.bilibili.com/"
DEFAULT_PROFILE_DIR = PROJECT_ROOT / "browser-profile"
DEFAULT_BROWSERS_PATH = PROJECT_ROOT / ".playwright-browsers"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Open the project-owned browser profile for manual login.",
    )
    parser.add_argument(
        "url",
        nargs="?",
        default=DEFAULT_URL,
        help="URL to open for login.",
    )
    parser.add_argument(
        "--profile-dir",
        type=Path,
        default=DEFAULT_PROFILE_DIR,
        help="Project-owned browser profile directory.",
    )
    parser.add_argument(
        "--wait-seconds",
        type=int,
        default=None,
        help="Keep the login browser open for this many seconds instead of waiting for Enter.",
    )
    return parser


async def run() -> int:
    args = build_parser().parse_args()
    args.profile_dir.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(DEFAULT_BROWSERS_PATH))

    async with async_playwright() as p:
        context = await p.chromium.launch_persistent_context(
            user_data_dir=str(args.profile_dir),
            headless=False,
            viewport={"width": 1440, "height": 1200},
        )
        page = context.pages[0] if context.pages else await context.new_page()
        await page.goto(args.url, wait_until="load", timeout=60_000)

        print("")
        print("Login browser is open.")
        print(f"Profile: {args.profile_dir}")
        if args.wait_seconds:
            print(f"Log in manually. This window will stay open for {args.wait_seconds} seconds.")
            await asyncio.sleep(args.wait_seconds)
        else:
            print("Log in manually, then return here and press Enter to close it.")
            loop = asyncio.get_running_loop()
            await loop.run_in_executor(None, input)
        await context.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run()))
