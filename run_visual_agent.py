from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from visual_web_agent.agent import VisualWebAgent  # noqa: E402
from visual_web_agent.browser import UrlPolicyError  # noqa: E402
from visual_web_agent.vision import DEFAULT_QUESTION  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run the packaged visual web agent against one URL.",
    )
    parser.add_argument("url", help="HTTP or HTTPS URL to inspect.")
    parser.add_argument(
        "--question",
        default=DEFAULT_QUESTION,
        help="Question or instruction for the visual sub-agent.",
    )
    parser.add_argument(
        "--full-page",
        action="store_true",
        help="Capture the full scrollable page.",
    )
    parser.add_argument(
        "--allow-private-network",
        action="store_true",
        help="Allow localhost/private network URLs.",
    )
    parser.add_argument(
        "--no-organize",
        action="store_true",
        help="Skip the organizer pass.",
    )
    parser.add_argument(
        "--no-profile",
        action="store_true",
        help="Do not reuse visual-web-agent/browser-profile.",
    )
    return parser


async def run() -> int:
    args = build_parser().parse_args()
    agent = VisualWebAgent(use_profile=not args.no_profile)
    try:
        result = await agent.analyze(
            args.url,
            question=args.question,
            full_page=args.full_page,
            allow_private_network=args.allow_private_network,
            organize=not args.no_organize,
        )
    except UrlPolicyError as exc:
        print(f"URL rejected: {exc}")
        return 2

    print(f"Output:     {result.output_dir}")
    print(f"Screenshot: {result.screenshot_path}")
    print(f"Raw:        {result.raw_analysis_path}")
    print(f"Analysis:   {result.analysis_path}")
    print(f"Metadata:   {result.metadata_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run()))
