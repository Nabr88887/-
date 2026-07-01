from __future__ import annotations

import argparse
import asyncio
import os
from pathlib import Path

from .agent import VisualWebAgent
from .browser import UrlPolicyError
from .config import default_model
from .vision import DEFAULT_QUESTION


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="visual-web-agent",
        description="Open a URL, screenshot it, and analyze the screenshot.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    analyze = subparsers.add_parser("analyze", help="Analyze a webpage URL.")
    analyze.add_argument("url", help="HTTP or HTTPS URL to inspect.")
    analyze.add_argument(
        "--question",
        default=DEFAULT_QUESTION,
        help="Question or instruction for the vision model.",
    )
    analyze.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Output directory for screenshot and reports. Defaults to visual-web-agent/runs/<timestamp>.",
    )
    analyze.add_argument(
        "--profile-dir",
        type=Path,
        default=None,
        help="Browser profile directory. Defaults to visual-web-agent/browser-profile.",
    )
    analyze.add_argument(
        "--no-profile",
        action="store_true",
        help="Do not reuse the project-owned browser profile.",
    )
    analyze.add_argument(
        "--model",
        default=default_model(),
        help="Vision-capable model name used by the screenshot sub-agent.",
    )
    analyze.add_argument(
        "--organizer-model",
        default=os.environ.get("OPENAI_ORGANIZER_MODEL"),
        help="Model used to organize the visual sub-agent result. Defaults to --model.",
    )
    analyze.add_argument(
        "--no-organize",
        action="store_true",
        help="Write only the raw visual analysis without the organizer pass.",
    )
    analyze.add_argument(
        "--full-page",
        action="store_true",
        help="Capture the full scrollable page instead of only the viewport.",
    )
    analyze.add_argument(
        "--allow-private-network",
        action="store_true",
        help="Allow localhost/private network URLs.",
    )
    analyze.add_argument(
        "--wait-until",
        default="networkidle",
        choices=["commit", "domcontentloaded", "load", "networkidle"],
        help="Playwright navigation wait condition.",
    )
    analyze.add_argument(
        "--timeout-ms",
        type=int,
        default=30_000,
        help="Navigation timeout in milliseconds.",
    )
    analyze.add_argument(
        "--settle-ms",
        type=int,
        default=1_000,
        help="Extra wait after navigation before screenshot.",
    )
    analyze.add_argument(
        "--viewport-width",
        type=int,
        default=1440,
        help="Browser viewport width.",
    )
    analyze.add_argument(
        "--viewport-height",
        type=int,
        default=1200,
        help="Browser viewport height.",
    )
    return parser


async def run_analyze(args: argparse.Namespace) -> int:
    agent = VisualWebAgent(
        model=args.model,
        organizer_model=args.organizer_model,
        output_dir=args.out,
        profile_dir=args.profile_dir,
        use_profile=not args.no_profile,
    )
    try:
        result = await agent.analyze(
            args.url,
            question=args.question,
            allow_private_network=args.allow_private_network,
            full_page=args.full_page,
            wait_until=args.wait_until,
            timeout_ms=args.timeout_ms,
            settle_ms=args.settle_ms,
            viewport_width=args.viewport_width,
            viewport_height=args.viewport_height,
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


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    if args.command == "analyze":
        raise SystemExit(asyncio.run(run_analyze(args)))
    parser.error(f"Unknown command: {args.command}")


if __name__ == "__main__":
    main()
