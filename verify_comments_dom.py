from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from playwright.sync_api import Page, sync_playwright  # noqa: E402

from yuanshen_collect import DEFAULT_BROWSERS_PATH, DEFAULT_PROFILE_DIR, extract_bvid  # noqa: E402


COMMENT_DOM_SCRIPT = r"""
() => {
  const clean = (value) => (value || '').replace(/\s+/g, ' ').trim();
  const visible = (element) => {
    const rect = element.getBoundingClientRect();
    const style = window.getComputedStyle(element);
    return rect.width > 0 && rect.height > 0 && style.visibility !== 'hidden' && style.display !== 'none';
  };
  const deepQueryAll = (selectors) => {
    const results = [];
    const seen = new Set();
    const visit = (root) => {
      if (!root || !root.querySelectorAll) return;
      for (const selector of selectors) {
        for (const element of root.querySelectorAll(selector)) {
          if (!seen.has(element)) {
            seen.add(element);
            results.push(element);
          }
        }
      }
      for (const element of root.querySelectorAll('*')) {
        if (element.shadowRoot) visit(element.shadowRoot);
      }
    };
    visit(document);
    return results;
  };
  const deepQueryOne = (root, selectors) => {
    if (!root) return null;
    const scopes = [root];
    if (root.shadowRoot) scopes.push(root.shadowRoot);
    for (const scope of scopes) {
      if (!scope.querySelector) continue;
      for (const selector of selectors) {
        const node = scope.querySelector(selector);
        if (node) return node;
      }
    }
    return null;
  };
  const pickText = (root, selectors) => {
    const node = deepQueryOne(root, selectors);
    if (node && visible(node)) {
      const text = clean(node.innerText || node.textContent);
      if (text) return text;
    }
    return '';
  };
  const rootSelectors = [
    'bili-comment-thread-renderer',
    'bili-comment-renderer',
    'bili-comment-reply-renderer',
    'bili-comments',
    'bili-comments-header-renderer',
    '.root-reply-container',
    '.reply-item',
    '.sub-reply-item',
    '.comment-item',
    '.list-item'
  ];
  const roots = deepQueryAll(rootSelectors).filter(visible);

  const authorSelectors = [
    '.user-name',
    '.sub-user-name',
    '.nickname',
    '.reply-author',
    '.name',
    'a[href*="space.bilibili.com"]'
  ];
  const textSelectors = [
    '#content',
    '.reply-content',
    '.root-reply-content',
    '.sub-reply-content',
    '.content',
    '.content-warp .content',
    '.reply-content-container',
    '.comment-content',
    '.text'
  ];
  const timeSelectors = [
    '.reply-time',
    '.sub-reply-time',
    '.time',
    '.reply-info span'
  ];

  const comments = [];
  const seen = new Set();
  for (const root of roots) {
    let text = pickText(root, textSelectors);
    if (!text) {
      const raw = clean(root.innerText || root.textContent);
      const lines = raw.split(/\s+/).filter(Boolean);
      text = lines.slice(1, 18).join(' ');
    }
    text = text
      .replace(/^置顶\s*/, '')
      .replace(/\s*(回复|点赞|点踩|分享|举报)\s*$/g, '')
      .trim();
    if (!text || text.length < 2) continue;
    const author = pickText(root, authorSelectors);
    const time = pickText(root, timeSelectors);
    const key = `${author}|${text}`;
    if (seen.has(key)) continue;
    seen.add(key);
    comments.push({ author, text, time });
  }

  const pageText = clean(document.body ? document.body.innerText : '');
  const shadowText = deepQueryAll(['bili-comments', 'bili-comment-thread-renderer', 'bili-comment-renderer'])
    .map((node) => clean(node.innerText || node.textContent))
    .filter(Boolean)
    .join(' ');
  const title = clean(document.querySelector('h1')?.innerText || document.title);
  return { title, url: location.href, comments, pageText, shadowText };
}
"""


def read_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def normalize_text(value: str) -> str:
    value = re.sub(r"\s+", "", value or "")
    value = value.replace("\u200b", "").replace("\ufeff", "")
    return value.strip().lower()


def ratio(left: str, right: str) -> float:
    left_norm = normalize_text(left)
    right_norm = normalize_text(right)
    if not left_norm or not right_norm:
        return 0.0
    if left_norm == right_norm:
        return 1.0
    if left_norm in right_norm or right_norm in left_norm:
        return min(len(left_norm), len(right_norm)) / max(len(left_norm), len(right_norm))
    return difflib.SequenceMatcher(None, left_norm, right_norm).ratio()


def load_visual_comments(root: Path) -> dict[str, dict[str, Any]]:
    grouped: dict[str, dict[str, Any]] = {}
    for comments_path in (root / "videos").glob("*/comments.json"):
        metadata = read_json(comments_path.parent / "metadata.json", {})
        page_url = str(metadata.get("page_url") or "")
        bvid = str(metadata.get("bvid") or extract_bvid(page_url))
        if not bvid:
            continue
        comments = read_json(comments_path, [])
        bucket = grouped.setdefault(
            bvid,
            {
                "bvid": bvid,
                "url": page_url or f"https://www.bilibili.com/video/{bvid}/",
                "titles": set(),
                "comments": [],
            },
        )
        if page_url and len(page_url) > len(str(bucket.get("url", ""))):
            bucket["url"] = page_url
        title = metadata.get("visible_video_title") or (metadata.get("source_card") or {}).get("title") or comments_path.parent.name
        if title:
            bucket["titles"].add(str(title))
        for index, comment in enumerate(comments):
            text = str((comment or {}).get("text", "")).strip()
            if not text:
                continue
            bucket["comments"].append(
                {
                    "author": str((comment or {}).get("author", "")).strip(),
                    "text": text,
                    "time": str((comment or {}).get("time", "")).strip(),
                    "source_file": str(comments_path.relative_to(root)),
                    "source_index": index,
                }
            )

    for bucket in grouped.values():
        bucket["titles"] = sorted(bucket["titles"])
        unique = []
        seen = set()
        for item in bucket["comments"]:
            key = f"{normalize_text(item.get('author', ''))}|{normalize_text(item.get('text', ''))}"
            if key in seen:
                continue
            seen.add(key)
            unique.append(item)
        bucket["comments"] = unique
    return grouped


def collect_dom_comments(
    page: Page,
    url: str,
    scroll_rounds: int,
    wait_ms: int,
    max_comments: int,
    screenshot_path: Path | None = None,
) -> dict[str, Any]:
    page.goto(url, wait_until="domcontentloaded", timeout=60_000)
    page.wait_for_timeout(wait_ms)
    page.evaluate(
        r"""
        () => {
          const selectors = ['bili-comments', '#comment', '.comment', '.reply-warp', '.comment-m'];
          for (const selector of selectors) {
            const node = document.querySelector(selector);
            if (node) {
              node.scrollIntoView({block: 'center'});
              return true;
            }
          }
          window.scrollTo(0, Math.max(0, document.body.scrollHeight * 0.45));
          return false;
        }
        """
    )
    page.wait_for_timeout(wait_ms * 2)
    best: dict[str, Any] = {"title": "", "url": page.url, "comments": [], "pageText": ""}
    seen_counts = []
    for _ in range(scroll_rounds + 1):
        data = page.evaluate(COMMENT_DOM_SCRIPT)
        if len(data.get("comments", [])) >= len(best.get("comments", [])):
            best = data
        seen_counts.append(len(data.get("comments", [])))
        if len(best.get("comments", [])) >= max_comments:
            break
        page.mouse.wheel(0, 1200)
        page.wait_for_timeout(wait_ms)
    best["comments"] = best.get("comments", [])[:max_comments]
    best["seen_counts"] = seen_counts
    if screenshot_path:
        screenshot_path.parent.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(screenshot_path), full_page=False)
    return best


def match_comments(visual: list[dict[str, Any]], dom: list[dict[str, Any]], threshold: float) -> dict[str, Any]:
    matched = []
    unmatched = []
    used_dom = set()
    for item in visual:
        best_index = -1
        best_score = 0.0
        for index, dom_item in enumerate(dom):
            if index in used_dom:
                continue
            score = ratio(str(item.get("text", "")), str(dom_item.get("text", "")))
            if score > best_score:
                best_score = score
                best_index = index
        if best_index >= 0 and best_score >= threshold:
            used_dom.add(best_index)
            matched.append({"visual": item, "dom": dom[best_index], "score": round(best_score, 4)})
        else:
            unmatched.append({"visual": item, "best_score": round(best_score, 4)})
    return {
        "visual_count": len(visual),
        "dom_count": len(dom),
        "matched_count": len(matched),
        "accuracy": (len(matched) / len(visual)) if visual else None,
        "matched": matched,
        "unmatched": unmatched,
    }


def write_markdown(report_path: Path, report: dict[str, Any]) -> None:
    lines = [
        "# DOM Verification Report",
        "",
        f"- Generated: {report['generated_at']}",
        f"- Collection root: `{report['root']}`",
        f"- Videos verified: {report['videos_verified']}",
        f"- Visual comments checked: {report['visual_comments_checked']}",
        f"- DOM comments loaded: {report['dom_comments_loaded']}",
        f"- Matched comments: {report['matched_comments']}",
        f"- Accuracy: {report['accuracy_percent']:.2f}%" if report["verifiable_comments"] else "- Accuracy: N/A (DOM comments unavailable)",
        f"- DOM unavailable videos: {report['dom_unavailable_videos']}",
        "",
        "## Per Video",
        "",
        "| BVID | Visual | DOM loaded | Matched | Accuracy | Title |",
        "| --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for item in report["videos"]:
        title = (item.get("titles") or [""])[0].replace("|", "\\|")
        accuracy = item.get("accuracy")
        if item.get("dom_unavailable"):
            accuracy_text = "DOM unavailable"
        else:
            accuracy_text = "" if accuracy is None else f"{accuracy * 100:.2f}%"
        lines.append(
            f"| {item['bvid']} | {item['visual_count']} | {item['dom_count']} | "
            f"{item['matched_count']} | {accuracy_text} | {title} |"
        )
    lines.extend(["", "## Unmatched Samples", ""])
    for item in report["videos"]:
        samples = item.get("unmatched_samples") or []
        if not samples:
            continue
        lines.append(f"### {item['bvid']}")
        lines.append("")
        for sample in samples[:5]:
            text = str(sample.get("visual", {}).get("text", "")).replace("\n", " ")
            lines.append(f"- score {sample.get('best_score')}: {text[:180]}")
        lines.append("")
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Verify screenshot-collected comments against Bilibili page DOM.")
    parser.add_argument("--root", type=Path, default=PROJECT_ROOT / "runs" / "yuanshen")
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--max-videos", type=int, default=10)
    parser.add_argument("--max-comments-per-video", type=int, default=100)
    parser.add_argument("--max-dom-comments", type=int, default=180)
    parser.add_argument("--scroll-rounds", type=int, default=30)
    parser.add_argument("--wait-ms", type=int, default=1200)
    parser.add_argument("--threshold", type=float, default=0.92)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    root = args.root
    out_dir = args.out or (root / "dom_verification" / datetime.now().strftime("%Y%m%d-%H%M%S"))
    grouped = load_visual_comments(root)
    candidates = [
        item
        for item in grouped.values()
        if item.get("comments")
    ]
    candidates.sort(key=lambda item: len(item["comments"]), reverse=True)
    selected = candidates[: args.max_videos]

    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(DEFAULT_BROWSERS_PATH))
    videos = []
    totals = defaultdict(int)
    out_dir.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=str(DEFAULT_PROFILE_DIR),
            headless=True,
            viewport={"width": 1440, "height": 1800},
        )
        page = context.pages[0] if context.pages else context.new_page()
        try:
            for item in selected:
                visual_comments = item["comments"][: args.max_comments_per_video]
                dom_data = collect_dom_comments(
                    page,
                    item["url"],
                    scroll_rounds=args.scroll_rounds,
                    wait_ms=args.wait_ms,
                    max_comments=args.max_dom_comments,
                    screenshot_path=out_dir / f"{item['bvid']}-page.png",
                )
                write_json(out_dir / f"{item['bvid']}-dom.json", dom_data)
                dom_unavailable = bool(visual_comments) and not dom_data.get("comments")
                matched = match_comments(visual_comments, dom_data.get("comments", []), args.threshold)
                video_report = {
                    "bvid": item["bvid"],
                    "url": item["url"],
                    "titles": item["titles"],
                    "visual_count": matched["visual_count"],
                    "dom_count": matched["dom_count"],
                    "matched_count": matched["matched_count"],
                    "accuracy": None if dom_unavailable else matched["accuracy"],
                    "dom_unavailable": dom_unavailable,
                    "unmatched_samples": matched["unmatched"][:10],
                }
                write_json(out_dir / f"{item['bvid']}-matches.json", matched)
                videos.append(video_report)
                totals["visual"] += matched["visual_count"]
                totals["dom"] += matched["dom_count"]
                totals["matched"] += matched["matched_count"]
                if dom_unavailable:
                    totals["dom_unavailable_videos"] += 1
                else:
                    totals["verifiable"] += matched["visual_count"]
        finally:
            context.close()

    report = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "root": str(root),
        "output_dir": str(out_dir),
        "videos_verified": len(videos),
        "visual_comments_checked": totals["visual"],
        "verifiable_comments": totals["verifiable"],
        "dom_comments_loaded": totals["dom"],
        "matched_comments": totals["matched"],
        "dom_unavailable_videos": totals["dom_unavailable_videos"],
        "accuracy": (totals["matched"] / totals["verifiable"]) if totals["verifiable"] else None,
        "accuracy_percent": ((totals["matched"] / totals["verifiable"]) * 100) if totals["verifiable"] else 0.0,
        "videos": videos,
    }
    write_json(out_dir / "verification_report.json", report)
    write_markdown(out_dir / "verification_report.md", report)
    print(out_dir)
    print(f"accuracy={report['accuracy_percent']:.2f}% matched={totals['matched']}/{totals['visual']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
