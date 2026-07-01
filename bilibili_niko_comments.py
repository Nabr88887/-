from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from visual_web_agent.visual_loop import VisualBrowserAgent  # noqa: E402


BILIBILI_NIKO_TASK = """Use screenshots only.

Goal:
1. Start from the visible Bilibili search results page for Niko.
2. Open the first visible video result that looks like a normal video.
3. Navigate to the visible comment area.
4. Read the first 10 unique clearly visible comments across screenshots. They do not need to all be visible in the same screenshot.
5. Produce a final Markdown report with:
   - video number
   - visible video title
   - visible URL or BVID if visible
   - the first 10 visible comments
   - screenshot step references supporting the extraction

Important constraints:
- Do not use DOM, HTML, APIs, network responses, cookies, local files, or hidden page data.
- Use only screenshot-visible information.
- Control the browser only with click, type, press, scroll, wait, and done actions.
- Do not use the search box unless the search results page is clearly broken.
- Whenever a comment is clearly readable, put it in `extracted` before scrolling.
- Use cumulative extracted comments from prior steps; once 10 unique comments have been collected, return `done`.
- If the page shows a login wall, loading failure, blocked state, or not enough visible comments, state that explicitly.
- Do not invent comments that are not clearly visible."""


START_URL = "https://search.bilibili.com/all?keyword=Niko"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run the visual-only Bilibili Niko comments task.",
    )
    parser.add_argument("--max-steps", type=int, default=80)
    parser.add_argument("--headed", action="store_true")
    parser.add_argument(
        "--model",
        default=None,
        help="Vision-capable model. Defaults to OPENAI_MODEL or the project default.",
    )
    return parser


async def run() -> int:
    args = build_parser().parse_args()
    agent = VisualBrowserAgent(model=args.model)
    result = await agent.run(
        start_url=START_URL,
        task=BILIBILI_NIKO_TASK,
        max_steps=args.max_steps,
        headed=args.headed,
    )
    print(f"Output: {result.output_dir}")
    print(f"Report: {result.report_path}")
    print(f"Steps:  {result.steps_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run()))
