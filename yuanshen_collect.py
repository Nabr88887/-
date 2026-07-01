from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from playwright.sync_api import Page, sync_playwright  # noqa: E402

from visual_web_agent.config import default_model, hydrate_openai_env_from_user, make_openai_client  # noqa: E402
from visual_web_agent.visual_loop import encode_image, parse_json_object  # noqa: E402


SPACE_URL = "https://space.bilibili.com/401742377/upload/video"
DEFAULT_OUT_DIR = PROJECT_ROOT / "runs" / "yuanshen"
DEFAULT_PROFILE_DIR = PROJECT_ROOT / "browser-profile"
DEFAULT_BROWSERS_PATH = PROJECT_ROOT / ".playwright-browsers"
BVID_RE = re.compile(r"(BV[0-9A-Za-z]+)")


LISTING_PROMPT = """You read Bilibili screenshots only.

Return exactly one JSON object:
{
  "observation": "short visible-page description",
  "cards": [
    {
      "visible_index": 1,
      "title": "visible video title",
      "date": "visible publish date if visible",
      "duration": "visible duration if visible",
      "x": 0,
      "y": 0
    }
  ]
}

Rules:
- Use only visible screenshot text.
- Include normal video cards only.
- x and y must be screenshot coordinates inside the clickable thumbnail or title.
- Prefer top-to-bottom, left-to-right order.
- If a field is not visible, use an empty string.
- Return at most 20 cards."""


COMMENT_PROMPT = """You read Bilibili video comment screenshots only.

Return exactly one JSON object:
{
  "observation": "short visible-page description",
  "video_title": "visible video title if visible",
  "comments_area_visible": true,
  "comments": [
    {
      "author": "visible author if visible",
      "text": "full clearly visible comment text",
      "time": "visible comment time if visible",
      "like_count": "visible like count if visible"
    }
  ],
  "blocked_or_limited": ""
}

Rules:
- Use only text clearly visible in the screenshot.
- Do not infer, translate, normalize, or invent comments.
- Exclude UI labels, buttons, tabs, titles, recommendation cards, and danmaku.
- Include every clearly readable top-level comment and readable reply shown in the screenshot.
- If the comment area is not visible, set comments_area_visible to false and comments to [].
- If login, CAPTCHA, loading failure, or access limitation is visible, describe it in blocked_or_limited."""


SUMMARY_PROMPT = """You summarize visible Bilibili comment evidence.

Given collected comments from official Genshin Impact videos, write a concise Markdown timeline of player sentiment changes over time.
Use only the provided collected data. Mention evidence gaps and collection limits."""


def now_stamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def sanitize_name(value: str, fallback: str) -> str:
    value = re.sub(r"[\\/:*?\"<>|]+", "_", value).strip()
    value = re.sub(r"\s+", " ", value)
    value = value[:90].strip(" .")
    return value or fallback


def extract_bvid(value: str) -> str:
    match = BVID_RE.search(value or "")
    return match.group(1) if match else ""


def load_env_file(path: Path) -> None:
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        name = name.strip()
        value = value.strip()
        if name and value and not os.environ.get(name):
            os.environ[name] = value


def read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def append_log(path: Path, message: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    line = f"[{datetime.now().isoformat(timespec='seconds')}] {message}\n"
    path.write_text(path.read_text(encoding="utf-8") + line if path.exists() else line, encoding="utf-8")


class YuanshenCollector:
    def __init__(
        self,
        *,
        out_dir: Path,
        deadline: datetime,
        max_videos: int | None,
        comments_per_video: int,
        model: str | None = None,
        summarize: bool = False,
        request_interval_seconds: float = 8.0,
        rate_limit_cooldown_seconds: float = 300.0,
        timeout_cooldown_seconds: float = 60.0,
        service_unavailable_cooldown_seconds: float = 300.0,
        viewport_height: int = 1800,
        resume_partial: bool = False,
    ) -> None:
        self.out_dir = out_dir
        self.deadline = deadline
        self.max_videos = max_videos
        self.comments_per_video = comments_per_video
        self.model = model or default_model()
        self.summarize = summarize
        self.request_interval_seconds = request_interval_seconds
        self.rate_limit_cooldown_seconds = rate_limit_cooldown_seconds
        self.timeout_cooldown_seconds = timeout_cooldown_seconds
        self.service_unavailable_cooldown_seconds = service_unavailable_cooldown_seconds
        self.viewport_height = viewport_height
        self.resume_partial = resume_partial
        self.last_model_request_at = 0.0
        self._client = None
        self.state_path = out_dir / "state.json"
        self.log_path = out_dir / "collector.log"
        self.state = read_json(
            self.state_path,
            {
                "space_url": SPACE_URL,
                "started_at": datetime.now().isoformat(timespec="seconds"),
                "visited_video_keys": [],
                "visited_bvids": [],
                "videos": [],
            },
        )
        self.state.setdefault("visited_video_keys", [])
        self.state.setdefault("visited_bvids", [])
        self.state.setdefault("invalid_video_clicks", [])
        self.canonicalize_state()

    @property
    def client(self):
        if self._client is None:
            self._client = make_openai_client()
        return self._client

    def deadline_reached(self) -> bool:
        return datetime.now() >= self.deadline

    def vision_json(self, screenshot_path: Path, prompt: str, *, label: str) -> dict[str, Any]:
        for attempt in range(1, 4):
            try:
                elapsed = time.monotonic() - self.last_model_request_at
                if elapsed < self.request_interval_seconds:
                    time.sleep(self.request_interval_seconds - elapsed)
                self.last_model_request_at = time.monotonic()
                response = self.client.responses.create(
                    model=self.model,
                    input=[
                        {
                            "role": "system",
                            "content": [{"type": "input_text", "text": prompt}],
                        },
                        {
                            "role": "user",
                            "content": [
                                {"type": "input_text", "text": f"Screenshot label: {label}"},
                                {"type": "input_image", "image_url": encode_image(screenshot_path)},
                            ],
                        },
                    ],
                )
                text = getattr(response, "output_text", None) or ""
                if not text:
                    chunks: list[str] = []
                    for item in getattr(response, "output", []) or []:
                        for content in getattr(item, "content", []) or []:
                            value = getattr(content, "text", None)
                            if value:
                                chunks.append(value)
                    text = "\n".join(chunks)
                return parse_json_object(text)
            except Exception as exc:
                append_log(self.log_path, f"{label}: vision attempt {attempt} failed: {exc.__class__.__name__}: {exc}")
                exc_text = f"{exc.__class__.__name__}: {exc}".lower()
                if "ratelimit" in exc_text or "429" in exc_text or "too many pending" in exc_text:
                    cooldown = min(self.rate_limit_cooldown_seconds * attempt, 900)
                    append_log(self.log_path, f"{label}: rate limited, cooling down for {cooldown:.0f}s")
                    time.sleep(cooldown)
                elif "timeout" in exc_text:
                    cooldown = min(self.timeout_cooldown_seconds * attempt, 300)
                    append_log(self.log_path, f"{label}: timed out, cooling down for {cooldown:.0f}s")
                    time.sleep(cooldown)
                elif "503" in exc_text or "service temporarily unavailable" in exc_text or "service unavailable" in exc_text:
                    cooldown = min(self.service_unavailable_cooldown_seconds * attempt, 1200)
                    append_log(self.log_path, f"{label}: service unavailable, cooling down for {cooldown:.0f}s")
                    time.sleep(cooldown)
                else:
                    time.sleep(15 * attempt)
        return {"observation": "vision failed", "cards": [], "comments": [], "comments_area_visible": False}

    def save_state(self) -> None:
        write_json(self.state_path, self.state)

    def canonicalize_state(self) -> None:
        by_bvid: dict[str, dict[str, Any]] = {}
        invalid: list[dict[str, Any]] = list(self.state.get("invalid_video_clicks", []))
        for video in self.state.get("videos", []):
            bvid = str(video.get("bvid") or extract_bvid(str(video.get("page_url", ""))))
            if not bvid:
                if int(video.get("comments_collected", 0) or 0) == 0:
                    invalid.append(
                        {
                            "source_card": video.get("source_card") or {},
                            "page_url": video.get("page_url", ""),
                            "reason": video.get("blocked_or_limited") or "No BVID in page URL.",
                            "recorded_at": video.get("finished_at") or datetime.now().isoformat(timespec="seconds"),
                        }
                    )
                continue
            video["bvid"] = bvid
            current = by_bvid.get(bvid)
            if current is None:
                by_bvid[bvid] = video
                continue
            cur_count = int(current.get("comments_collected", 0) or 0)
            new_count = int(video.get("comments_collected", 0) or 0)
            if new_count > cur_count or (new_count == cur_count and video.get("finished_at", "") > current.get("finished_at", "")):
                by_bvid[bvid] = video
        self.state["videos"] = list(by_bvid.values())
        self.state["visited_bvids"] = sorted(by_bvid.keys())
        self.state["invalid_video_clicks"] = invalid

    def video_key(self, card: dict[str, Any]) -> str:
        return f"{card.get('date','')}|{card.get('title','')}"

    def capture_listing_cards(self, page: Page, listing_dir: Path, index: int) -> list[dict[str, Any]]:
        screenshot = listing_dir / f"listing-{index:04d}.png"
        page.screenshot(path=str(screenshot), full_page=False)
        result = self.vision_json(screenshot, LISTING_PROMPT, label=f"listing {index}")
        write_json(listing_dir / f"listing-{index:04d}.json", result)
        cards = result.get("cards", [])
        if not isinstance(cards, list):
            return []
        return [card for card in cards if isinstance(card, dict) and card.get("title")]

    def collect_comments_for_video(self, page: Page, video_dir: Path, card: dict[str, Any]) -> dict[str, Any]:
        screenshots_dir = video_dir / "screenshots"
        comments_path = video_dir / "comments.json"
        meta_path = video_dir / "metadata.json"
        comments: list[dict[str, Any]] = read_json(comments_path, [])
        seen = {self.comment_key(item) for item in comments}
        no_new_rounds = 0
        video_title = str(card.get("title", ""))
        blocked = ""

        write_json(
            meta_path,
            {
                "source_card": card,
                "page_url": page.url,
                "started_at": datetime.now().isoformat(timespec="seconds"),
                "target_comments": self.comments_per_video,
            },
        )

        page.wait_for_timeout(4_000)
        for _ in range(80):
            if self.deadline_reached():
                break
            screenshot = screenshots_dir / f"comment-step-{len(list(screenshots_dir.glob('*.png'))) + 1:04d}.png"
            screenshots_dir.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(screenshot), full_page=False)
            result = self.vision_json(screenshot, COMMENT_PROMPT, label=f"comments {video_title}")
            write_json(screenshot.with_suffix(".json"), result)
            if result.get("video_title"):
                video_title = str(result.get("video_title"))
            if result.get("blocked_or_limited"):
                blocked = str(result.get("blocked_or_limited"))

            new_count = 0
            for raw in result.get("comments", []) or []:
                if not isinstance(raw, dict):
                    continue
                text = str(raw.get("text", "")).strip()
                if not text:
                    continue
                item = {
                    "author": str(raw.get("author", "")).strip(),
                    "text": text,
                    "time": str(raw.get("time", "")).strip(),
                    "like_count": str(raw.get("like_count", "")).strip(),
                    "screenshot": str(screenshot.relative_to(self.out_dir)),
                }
                key = self.comment_key(item)
                if key in seen:
                    continue
                seen.add(key)
                comments.append(item)
                new_count += 1
                if len(comments) >= self.comments_per_video:
                    break
            write_json(comments_path, comments)
            if len(comments) >= self.comments_per_video:
                break
            if new_count == 0:
                no_new_rounds += 1
            else:
                no_new_rounds = 0
            if no_new_rounds >= 6 or blocked:
                break
            page.mouse.wheel(0, 950)
            page.wait_for_timeout(1_500)

        summary = {
            "source_card": card,
            "page_url": page.url,
            "bvid": extract_bvid(page.url),
            "visible_video_title": video_title,
            "comments_collected": len(comments),
            "target_comments": self.comments_per_video,
            "blocked_or_limited": blocked,
            "finished_at": datetime.now().isoformat(timespec="seconds"),
        }
        write_json(meta_path, summary)
        self.write_video_markdown(video_dir, summary, comments)
        return summary

    def comment_key(self, item: dict[str, Any]) -> str:
        return f"{item.get('author','')}|{item.get('text','')}"

    def write_video_markdown(self, video_dir: Path, summary: dict[str, Any], comments: list[dict[str, Any]]) -> None:
        lines = [
            f"# {summary.get('visible_video_title') or summary['source_card'].get('title', 'Video')}",
            "",
            f"- Page URL: {summary.get('page_url', '')}",
            f"- Visible date: {summary['source_card'].get('date', '')}",
            f"- Comments collected: {len(comments)} / {summary.get('target_comments')}",
            f"- Blocked or limited: {summary.get('blocked_or_limited') or 'No visible block'}",
            "",
            "## Comments",
            "",
        ]
        for index, comment in enumerate(comments, start=1):
            author = comment.get("author") or "(visible author unknown)"
            lines.append(f"{index}. **{author}**: {comment.get('text', '')}")
            detail = " / ".join(
                part
                for part in [
                    comment.get("time", ""),
                    f"likes {comment.get('like_count')}" if comment.get("like_count") else "",
                    comment.get("screenshot", ""),
                ]
                if part
            )
            if detail:
                lines.append(f"   - {detail}")
        video_dir.joinpath("comments.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def write_project_summary(self) -> None:
        videos = self.state.get("videos", [])
        lines = [
            "# 原神官方 B 站评论采集进度",
            "",
            f"- Updated: {datetime.now().isoformat(timespec='seconds')}",
            f"- Videos processed: {len(videos)}",
            f"- Target comments per video: {self.comments_per_video}",
            "",
            "## Video Progress",
            "",
        ]
        for item in videos:
            lines.append(
                f"- {item.get('comments_collected', 0)}/{self.comments_per_video}: "
                f"{item.get('visible_video_title') or item.get('source_card', {}).get('title', '')}"
            )
        self.out_dir.joinpath("progress.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def write_timeline_summary(self) -> None:
        materials = []
        for video in self.state.get("videos", [])[-40:]:
            source = video.get("source_card", {})
            folder = sanitize_name(str(source.get("title", "")), "video")
            comments = read_json(self.out_dir / "videos" / folder / "comments.json", [])
            materials.append(
                {
                    "date": source.get("date", ""),
                    "title": video.get("visible_video_title") or source.get("title", ""),
                    "comments_collected": video.get("comments_collected", 0),
                    "sample_comments": comments[:20],
                }
            )
        if not materials:
            return
        try:
            response = self.client.responses.create(
                model=self.model,
                input=[
                    {
                        "role": "system",
                        "content": [{"type": "input_text", "text": SUMMARY_PROMPT}],
                    },
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "input_text",
                                "text": json.dumps(materials, ensure_ascii=False, indent=2),
                            }
                        ],
                    },
                ],
            )
            text = getattr(response, "output_text", None) or ""
            self.out_dir.joinpath("timeline_summary.md").write_text(text.strip() + "\n", encoding="utf-8")
        except Exception as exc:
            append_log(self.log_path, f"timeline summary failed: {exc.__class__.__name__}: {exc}")

    def resume_partial_videos(self, page: Page) -> None:
        videos = list(self.state.get("videos", []))
        for index, video in enumerate(videos):
            if self.deadline_reached():
                break
            count = int(video.get("comments_collected", 0) or 0)
            if count >= self.comments_per_video:
                continue
            page_url = str(video.get("page_url", "")).strip()
            if not page_url.startswith("http"):
                continue
            bvid = str(video.get("bvid") or extract_bvid(page_url))
            if not bvid:
                continue
            source = video.get("source_card") or {}
            title = video.get("visible_video_title") or source.get("title") or f"video-{index + 1:04d}"
            video_dir = self.out_dir / "videos" / sanitize_name(str(source.get("title") or title), f"video-{index + 1:04d}")
            append_log(self.log_path, f"resuming partial {count}/{self.comments_per_video}: {title}")
            try:
                page.goto(page_url, wait_until="domcontentloaded", timeout=60_000)
                page.wait_for_timeout(4_000)
                summary = self.collect_comments_for_video(page, video_dir, source)
                summary_bvid = str(summary.get("bvid") or extract_bvid(str(summary.get("page_url", ""))))
                if summary_bvid and summary_bvid != bvid:
                    append_log(self.log_path, f"resume skipped mismatched bvid {summary_bvid} for expected {bvid}: {title}")
                    continue
                self.state["videos"][index] = summary
                self.canonicalize_state()
                self.save_state()
                self.write_project_summary()
            except Exception as exc:
                append_log(self.log_path, f"resume failed for {title}: {exc.__class__.__name__}: {exc}")

    def run(self) -> None:
        self.out_dir.mkdir(parents=True, exist_ok=True)
        os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(DEFAULT_BROWSERS_PATH))
        append_log(self.log_path, "collector starting")

        with sync_playwright() as p:
            context = p.chromium.launch_persistent_context(
                user_data_dir=str(DEFAULT_PROFILE_DIR),
                headless=True,
                viewport={"width": 1440, "height": self.viewport_height},
            )
            page = context.pages[0] if context.pages else context.new_page()
            try:
                page.goto(SPACE_URL, wait_until="domcontentloaded", timeout=60_000)
                page.wait_for_timeout(5_000)
                if self.resume_partial:
                    self.resume_partial_videos(page)
                    page.goto(SPACE_URL, wait_until="domcontentloaded", timeout=60_000)
                    page.wait_for_timeout(5_000)
                listing_dir = self.out_dir / "listing"
                listing_index = 1
                stale_listing_rounds = 0
                while not self.deadline_reached():
                    if self.max_videos == 0:
                        break
                    if self.max_videos and len(self.state.get("videos", [])) >= self.max_videos:
                        break
                    cards = self.capture_listing_cards(page, listing_dir, listing_index)
                    listing_index += 1
                    fresh_cards = [card for card in cards if self.video_key(card) not in self.state["visited_video_keys"]]
                    append_log(self.log_path, f"listing found {len(cards)} cards, {len(fresh_cards)} fresh")
                    if not fresh_cards:
                        stale_listing_rounds += 1
                        if stale_listing_rounds >= 5:
                            break
                    else:
                        stale_listing_rounds = 0

                    for card in fresh_cards:
                        if self.deadline_reached():
                            break
                        if self.max_videos and len(self.state.get("videos", [])) >= self.max_videos:
                            break
                        name = sanitize_name(str(card.get("title", "")), f"video-{len(self.state['videos']) + 1:04d}")
                        video_dir = self.out_dir / "videos" / name
                        video_dir.mkdir(parents=True, exist_ok=True)
                        append_log(self.log_path, f"processing {name}")

                        before_pages = len(context.pages)
                        page.mouse.click(float(card.get("x", 0)), float(card.get("y", 0)))
                        page.wait_for_timeout(4_000)
                        video_page = context.pages[-1] if len(context.pages) > before_pages else page
                        video_page.bring_to_front()
                        opened_bvid = extract_bvid(video_page.url)
                        if not opened_bvid:
                            append_log(self.log_path, f"skipping invalid video click with no bvid: {name} -> {video_page.url}")
                            self.state.setdefault("invalid_video_clicks", []).append(
                                {
                                    "source_card": card,
                                    "page_url": video_page.url,
                                    "reason": "Clicked card did not open a BVID video page.",
                                    "recorded_at": datetime.now().isoformat(timespec="seconds"),
                                }
                            )
                            key = self.video_key(card)
                            if key not in self.state["visited_video_keys"]:
                                self.state["visited_video_keys"].append(key)
                            self.save_state()
                            if video_page is not page:
                                video_page.close()
                                page.bring_to_front()
                            else:
                                page.goto(SPACE_URL, wait_until="domcontentloaded", timeout=60_000)
                                page.wait_for_timeout(3_000)
                            continue
                        if opened_bvid and opened_bvid in self.state["visited_bvids"]:
                            append_log(self.log_path, f"skipping duplicate bvid {opened_bvid}: {name}")
                            key = self.video_key(card)
                            if key not in self.state["visited_video_keys"]:
                                self.state["visited_video_keys"].append(key)
                            self.save_state()
                            if video_page is not page:
                                video_page.close()
                                page.bring_to_front()
                            else:
                                page.goto(SPACE_URL, wait_until="domcontentloaded", timeout=60_000)
                                page.wait_for_timeout(3_000)
                            continue
                        summary = self.collect_comments_for_video(video_page, video_dir, card)
                        key = self.video_key(card)
                        bvid = str(summary.get("bvid") or extract_bvid(str(summary.get("page_url", ""))))
                        if key not in self.state["visited_video_keys"]:
                            self.state["visited_video_keys"].append(key)
                        if bvid:
                            self.state["visited_bvids"].append(bvid)
                        self.state["videos"].append(summary)
                        self.canonicalize_state()
                        self.save_state()
                        self.write_project_summary()
                        if self.summarize and len(self.state.get("videos", [])) % 3 == 0:
                            self.write_timeline_summary()
                        if video_page is not page:
                            video_page.close()
                            page.bring_to_front()
                        else:
                            page.goto(SPACE_URL, wait_until="domcontentloaded", timeout=60_000)
                            page.wait_for_timeout(3_000)

                    page.mouse.wheel(0, 900)
                    page.wait_for_timeout(2_000)
                append_log(self.log_path, "collector finished")
                if self.summarize:
                    self.write_timeline_summary()
            finally:
                context.close()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Collect screenshot-visible comments from official Genshin Bilibili videos.")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--deadline", default=None, help="Local time deadline, e.g. 2026-06-23T07:00:00")
    parser.add_argument("--max-videos", type=int, default=None)
    parser.add_argument("--comments-per-video", type=int, default=100)
    parser.add_argument("--model", default=None)
    parser.add_argument("--summarize", action="store_true", help="Generate model timeline summaries during the run.")
    parser.add_argument("--request-interval-seconds", type=float, default=8.0)
    parser.add_argument("--rate-limit-cooldown-seconds", type=float, default=300.0)
    parser.add_argument("--timeout-cooldown-seconds", type=float, default=60.0)
    parser.add_argument("--service-unavailable-cooldown-seconds", type=float, default=300.0)
    parser.add_argument("--viewport-height", type=int, default=1800)
    parser.add_argument("--resume-partial", action="store_true", help="Before scanning listings, revisit known videos below the target comment count.")
    return parser.parse_args()


def main() -> int:
    load_env_file(PROJECT_ROOT.parent / ".env")
    load_env_file(PROJECT_ROOT / ".env")
    hydrate_openai_env_from_user()
    args = parse_args()
    deadline = datetime.fromisoformat(args.deadline) if args.deadline else datetime.now().replace(hour=7, minute=0, second=0, microsecond=0)
    if deadline <= datetime.now():
        deadline = deadline + timedelta(days=1)
    collector = YuanshenCollector(
        out_dir=args.out,
        deadline=deadline,
        max_videos=args.max_videos,
        comments_per_video=args.comments_per_video,
        model=args.model,
        summarize=args.summarize,
        request_interval_seconds=args.request_interval_seconds,
        rate_limit_cooldown_seconds=args.rate_limit_cooldown_seconds,
        timeout_cooldown_seconds=args.timeout_cooldown_seconds,
        service_unavailable_cooldown_seconds=args.service_unavailable_cooldown_seconds,
        viewport_height=args.viewport_height,
        resume_partial=args.resume_partial,
    )
    collector.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
