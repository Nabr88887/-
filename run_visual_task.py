from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from visual_web_agent.visual_loop import VisualBrowserAgent  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run a screenshot-only visual browser task.",
    )
    parser.add_argument("url", help="Start URL.")
    parser.add_argument("task", help="Task instruction.")
    parser.add_argument("--max-steps", type=int, default=40)
    parser.add_argument("--headed", action="store_true")
    parser.add_argument("--model", default=None)
    return parser


async def run() -> int:
    args = build_parser().parse_args()
    agent = VisualBrowserAgent(model=args.model)
    result = await agent.run(
        start_url=args.url,
        task=args.task,
        max_steps=args.max_steps,
        headed=args.headed,
    )
    print(f"Output: {result.output_dir}")
    print(f"Report: {result.report_path}")
    print(f"Steps:  {result.steps_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run()))
