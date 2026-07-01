from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

from playwright.sync_api import sync_playwright

PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from visual_web_agent.checkpoint import CheckpointStore, classify_error, read_json, write_json  # noqa: E402
from visual_web_agent.config import default_model, hydrate_openai_env_from_user  # noqa: E402
from visual_web_agent.pipeline import load_manifest, pipeline_path, prepare_run_directory  # noqa: E402
from visual_web_agent.preflight import run_preflight  # noqa: E402
from summarize_yuanshen import generate_summary  # noqa: E402
from yuanshen_collect import DEFAULT_BROWSERS_PATH, DEFAULT_PROFILE_DIR, YuanshenCollector  # noqa: E402


def deadline_from_minutes(minutes: int) -> datetime:
    return datetime.now() + timedelta(minutes=minutes)


def run_first_pass(manifest_data: dict, output_dir: Path, max_videos: int | None, comments: int | None) -> None:
    collection = manifest_data["collection"]
    collector = YuanshenCollector(
        out_dir=output_dir,
        deadline=deadline_from_minutes(60),
        max_videos=max_videos if max_videos is not None else int(collection.get("max_videos") or 1),
        comments_per_video=comments if comments is not None else int(collection["comments_per_video"]),
        model=default_model(),
        request_interval_seconds=float(collection.get("request_interval_seconds", 8)),
        rate_limit_cooldown_seconds=float(collection.get("rate_limit_cooldown_seconds", 300)),
        timeout_cooldown_seconds=float(collection.get("timeout_cooldown_seconds", 60)),
        viewport_height=int(collection.get("viewport_height", 1800)),
    )
    collector.run()


def run_discover(manifest_data: dict, output_dir: Path) -> None:
    target = manifest_data["target"]
    collection = manifest_data["collection"]
    collector = YuanshenCollector(
        out_dir=output_dir,
        deadline=deadline_from_minutes(20),
        max_videos=0,
        comments_per_video=int(collection["comments_per_video"]),
        model=default_model(),
        request_interval_seconds=float(collection.get("request_interval_seconds", 8)),
        rate_limit_cooldown_seconds=float(collection.get("rate_limit_cooldown_seconds", 300)),
        timeout_cooldown_seconds=float(collection.get("timeout_cooldown_seconds", 60)),
        viewport_height=int(collection.get("viewport_height", 1800)),
    )
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(DEFAULT_BROWSERS_PATH))
    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=str(DEFAULT_PROFILE_DIR),
            headless=True,
            viewport={"width": 1440, "height": int(collection.get("viewport_height", 1800))},
        )
        page = context.pages[0] if context.pages else context.new_page()
        try:
            page.goto(str(target["start_url"]), wait_until="domcontentloaded", timeout=60_000)
            page.wait_for_timeout(5_000)
            cards = collector.capture_listing_cards(page, output_dir / "listing", 1)
            write_json(
                output_dir / "discovery.json",
                {
                    "start_url": target["start_url"],
                    "cards_found": len(cards),
                    "cards": cards,
                    "evidence": ["listing/listing-0001.png", "listing/listing-0001.json"],
                },
            )
        finally:
            context.close()


def run_backfill(manifest_data: dict, output_dir: Path, max_videos: int | None, comments: int | None) -> None:
    collection = manifest_data["collection"]
    collector = YuanshenCollector(
        out_dir=output_dir,
        deadline=deadline_from_minutes(60),
        max_videos=max_videos,
        comments_per_video=comments if comments is not None else int(collection.get("backfill_comments_per_video", 100)),
        model=default_model(),
        request_interval_seconds=float(collection.get("request_interval_seconds", 8)),
        rate_limit_cooldown_seconds=float(collection.get("rate_limit_cooldown_seconds", 300)),
        timeout_cooldown_seconds=float(collection.get("timeout_cooldown_seconds", 60)),
        viewport_height=int(collection.get("viewport_height", 1800)),
        resume_partial=True,
    )
    collector.run()


def write_failure_summary(output_dir: Path) -> None:
    state = read_json(output_dir / "state.json", {"videos": []})
    failures = {
        "rate_limited": [],
        "timeout": [],
        "partial": [],
        "zero_comments": [],
        "blocked": [],
        "unknown": [],
    }
    for video in state.get("videos", []):
        count = int(video.get("comments_collected", 0) or 0)
        target = int(video.get("target_comments", 0) or 0)
        item = {
            "title": video.get("visible_video_title") or (video.get("source_card") or {}).get("title", ""),
            "comments_collected": count,
            "target_comments": target,
            "page_url": video.get("page_url", ""),
        }
        if video.get("blocked_or_limited") and (not target or count < target):
            failures["blocked"].append({**item, "reason": video.get("blocked_or_limited")})
        elif count == 0:
            failures["zero_comments"].append(item)
        elif target and count < target:
            failures["partial"].append(item)
    log_text = (output_dir / "collector.log").read_text(encoding="utf-8", errors="ignore") if (output_dir / "collector.log").exists() else ""
    category = classify_error(log_text)
    if category in {"rate_limited", "timeout"}:
        failures[category].append({"source": "collector.log", "reason": category})
    write_json(output_dir / "failures.json", failures)
    lines = ["# Failure Summary", ""]
    for name, items in failures.items():
        lines.append(f"- {name}: {len(items)}")
    (output_dir / "failure_summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_summary(output_dir: Path) -> None:
    write_failure_summary(output_dir)
    generate_summary(output_dir)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run a manifest-driven visual-web-agent pipeline.")
    parser.add_argument("pipeline", help="Pipeline name or manifest path.")
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument(
        "--phase",
        choices=["preflight", "discover", "first_pass", "backfill_partial", "retry_failed", "summarize", "all"],
        default="all",
    )
    parser.add_argument("--max-videos", type=int, default=None)
    parser.add_argument("--comments-per-video", type=int, default=None)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    hydrate_openai_env_from_user()
    manifest = load_manifest(pipeline_path(args.pipeline))
    output_dir = prepare_run_directory(manifest, args.out)
    checkpoints = CheckpointStore(output_dir)

    try:
        if args.phase in {"preflight", "all"}:
            checkpoints.start_phase("preflight")
            result = run_preflight(
                output_dir=output_dir,
                model=default_model(),
                bilibili_login_check=manifest.data.get("target", {}).get("site") == "bilibili",
                bilibili_start_url=manifest.data.get("target", {}).get("start_url"),
            )
            if not result["ok"]:
                checkpoints.fail_phase("preflight", "preflight failed")
                return 2
            checkpoints.complete_phase("preflight")

        if args.phase in {"discover", "all"}:
            checkpoints.start_phase("discover")
            run_discover(manifest.data, output_dir)
            checkpoints.complete_phase("discover")

        if args.phase in {"first_pass", "all"}:
            checkpoints.start_phase("first_pass")
            run_first_pass(manifest.data, output_dir, args.max_videos, args.comments_per_video)
            write_failure_summary(output_dir)
            checkpoints.complete_phase("first_pass")

        if args.phase in {"backfill_partial", "retry_failed"}:
            phase = args.phase
            checkpoints.start_phase(phase)
            run_backfill(manifest.data, output_dir, args.max_videos, args.comments_per_video)
            write_failure_summary(output_dir)
            checkpoints.complete_phase(phase)

        if args.phase in {"summarize", "all"}:
            checkpoints.start_phase("summarize")
            run_summary(output_dir)
            checkpoints.complete_phase("summarize")
    except Exception as exc:
        checkpoints.fail_phase(args.phase, f"{exc.__class__.__name__}: {exc}")
        checkpoints.add_failure(classify_error(str(exc)), {"phase": args.phase, "error": f"{exc.__class__.__name__}: {exc}"})
        raise

    print(f"Output: {output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
