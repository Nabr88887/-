from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import urllib.parse
import urllib.request
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent


def read_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def normalize(value: str) -> str:
    return re.sub(r"\s+", "", value or "").strip().lower()


def similarity(left: str, right: str) -> float:
    a = normalize(left)
    b = normalize(right)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def load_visual_groups(root: Path) -> dict[str, dict[str, Any]]:
    grouped: dict[str, dict[str, Any]] = {}
    for comments_path in (root / "videos").glob("*/comments.json"):
        metadata = read_json(comments_path.parent / "metadata.json", {})
        page_url = str(metadata.get("page_url") or "")
        match = re.search(r"(BV[0-9A-Za-z]+)", page_url)
        bvid = str(metadata.get("bvid") or (match.group(1) if match else ""))
        if not bvid:
            continue
        bucket = grouped.setdefault(
            bvid,
            {
                "bvid": bvid,
                "url": page_url,
                "titles": set(),
                "comments": [],
            },
        )
        title = metadata.get("visible_video_title") or (metadata.get("source_card") or {}).get("title") or comments_path.parent.name
        if title:
            bucket["titles"].add(str(title))
        for comment in read_json(comments_path, []):
            text = str((comment or {}).get("text", "")).strip()
            if text:
                bucket["comments"].append(
                    {
                        "author": str((comment or {}).get("author", "")).strip(),
                        "text": text,
                    }
                )
    for bucket in grouped.values():
        bucket["titles"] = sorted(bucket["titles"])
        uniq = []
        seen = set()
        for item in bucket["comments"]:
            key = f"{normalize(item.get('author',''))}|{normalize(item.get('text',''))}"
            if key in seen:
                continue
            seen.add(key)
            uniq.append(item)
        bucket["comments"] = uniq
    return grouped


def fetch_json(url: str, referer: str) -> dict[str, Any]:
    opener = urllib.request.build_opener()
    opener.addheaders = [
        ("User-Agent", "Mozilla/5.0"),
        ("Referer", referer),
        ("Accept", "application/json, text/plain, */*"),
        ("Accept-Encoding", "identity"),
    ]
    with opener.open(url, timeout=20) as resp:
        raw = resp.read()
        return json.loads(raw.decode("utf-8", errors="replace"))


def fetch_replies_for_bvid(bvid: str) -> dict[str, Any]:
    view = fetch_json(f"https://api.bilibili.com/x/web-interface/view?bvid={bvid}", f"https://www.bilibili.com/video/{bvid}/")
    data = view.get("data") or {}
    aid = data.get("aid")
    title = data.get("title", "")
    replies = []
    if aid:
        for mode in (3, 2, 1):
            next_offset = ""
            for page_no in range(1, 8):
                if next_offset:
                    url = (
                        "https://api.bilibili.com/x/v2/reply/main"
                        f"?type=1&oid={aid}&mode={mode}&pagination_str={urllib.parse.quote(json.dumps({'offset': next_offset}))}&ps=20"
                    )
                else:
                    url = f"https://api.bilibili.com/x/v2/reply/main?type=1&oid={aid}&mode={mode}&ps=20"
                page = fetch_json(url, f"https://www.bilibili.com/video/{bvid}/")
                time.sleep(0.5)
                page_data = page.get("data") or {}
                cursor = page_data.get("cursor") or {}
                items = page_data.get("replies") or []
                if not items and page_no == 1:
                    legacy = fetch_json(
                        f"https://api.bilibili.com/x/v2/reply?type=1&oid={aid}&sort={mode}&pn=1&ps=20",
                        f"https://www.bilibili.com/video/{bvid}/",
                    )
                    items = (legacy.get("data") or {}).get("replies") or []
                for item in items:
                    replies.append(
                        {
                            "author": (item.get("member") or {}).get("uname", ""),
                            "text": ((item.get("content") or {}).get("message", "") or "").strip(),
                        }
                    )
                    for reply in item.get("replies") or []:
                        replies.append(
                            {
                                "author": (reply.get("member") or {}).get("uname", ""),
                                "text": ((reply.get("content") or {}).get("message", "") or "").strip(),
                            }
                        )
                pagination = page_data.get("pagination_reply") or {}
                next_offset = str((pagination.get("next_offset") or ""))
                if not next_offset or not items or cursor.get("is_end"):
                    break
    uniq = []
    seen = set()
    for item in replies:
        key = f"{normalize(item['author'])}|{normalize(item['text'])}"
        if key in seen or not item["text"]:
            continue
        seen.add(key)
        uniq.append(item)
    return {"title": title, "aid": aid, "replies": uniq}


def match_counts(visual: list[dict[str, Any]], api: list[dict[str, Any]], threshold: float) -> dict[str, Any]:
    used = set()
    matched = []
    unmatched = []
    for item in visual:
        best_i = -1
        best_s = 0.0
        for i, reply in enumerate(api):
            if i in used:
                continue
            score = similarity(item.get("text", ""), reply.get("text", ""))
            if score > best_s:
                best_s = score
                best_i = i
        if best_i >= 0 and best_s >= threshold:
            used.add(best_i)
            matched.append({"visual": item, "api": api[best_i], "score": round(best_s, 4)})
        else:
            unmatched.append({"visual": item, "best_score": round(best_s, 4)})
    return {
        "visual_count": len(visual),
        "api_count": len(api),
        "matched_count": len(matched),
        "accuracy": (len(matched) / len(visual)) if visual else None,
        "matched": matched,
        "unmatched": unmatched,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify visual comments against Bilibili public reply API.")
    parser.add_argument("--root", type=Path, default=ROOT / "runs" / "yuanshen")
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--max-videos", type=int, default=10)
    parser.add_argument("--max-comments-per-video", type=int, default=50)
    parser.add_argument("--threshold", type=float, default=0.92)
    parser.add_argument("--request-delay", type=float, default=1.0)
    args = parser.parse_args()

    groups = load_visual_groups(args.root)
    selected = sorted(
        [item for item in groups.values() if item.get("comments")],
        key=lambda item: len(item["comments"]),
        reverse=True,
    )[: args.max_videos]

    out_dir = args.out or (args.root / "api_verification" / datetime.now().strftime("%Y%m%d-%H%M%S"))
    out_dir.mkdir(parents=True, exist_ok=True)
    videos = []
    totals = defaultdict(int)
    for item in selected:
        visual_comments = item["comments"][: args.max_comments_per_video]
        try:
            api_data = fetch_replies_for_bvid(item["bvid"])
        except Exception as exc:
            api_data = {
                "title": "",
                "aid": None,
                "replies": [],
                "error": f"{exc.__class__.__name__}: {exc}",
            }
        api_replies = api_data["replies"]
        write_json(out_dir / f"{item['bvid']}-api.json", api_data)
        report = match_counts(visual_comments, api_replies, args.threshold)
        videos.append(
            {
                "bvid": item["bvid"],
                "titles": item["titles"],
                "visual_count": report["visual_count"],
                "api_count": report["api_count"],
                "matched_count": report["matched_count"],
                "accuracy": report["accuracy"],
                "api_error": api_data.get("error", ""),
                "unmatched_samples": report["unmatched"][:10],
            }
        )
        totals["visual"] += report["visual_count"]
        totals["api"] += report["api_count"]
        totals["matched"] += report["matched_count"]
        if api_data.get("error"):
            totals["api_errors"] += 1
        elif report["api_count"] > 0:
            totals["verifiable_visual"] += report["visual_count"]
            totals["verifiable_matched"] += report["matched_count"]
        time.sleep(args.request_delay)

    summary = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "root": str(args.root),
        "output_dir": str(out_dir),
        "videos_verified": len(videos),
        "visual_comments_checked": totals["visual"],
        "api_comments_loaded": totals["api"],
        "matched_comments": totals["matched"],
        "api_error_videos": totals["api_errors"],
        "verifiable_visual_comments": totals["verifiable_visual"],
        "verifiable_matched_comments": totals["verifiable_matched"],
        "verifiable_accuracy": (totals["verifiable_matched"] / totals["verifiable_visual"]) if totals["verifiable_visual"] else None,
        "verifiable_accuracy_percent": ((totals["verifiable_matched"] / totals["verifiable_visual"]) * 100) if totals["verifiable_visual"] else 0.0,
        "api_coverage_percent": ((totals["verifiable_visual"] / totals["visual"]) * 100) if totals["visual"] else 0.0,
        "accuracy": (totals["matched"] / totals["visual"]) if totals["visual"] else None,
        "accuracy_percent": ((totals["matched"] / totals["visual"]) * 100) if totals["visual"] else 0.0,
        "videos": videos,
    }
    write_json(out_dir / "verification_report.json", summary)
    print(out_dir)
    print(f"accuracy={summary['accuracy_percent']:.2f}% matched={totals['matched']}/{totals['visual']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
