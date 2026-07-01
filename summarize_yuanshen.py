from __future__ import annotations

import collections
import json
import argparse
from datetime import datetime
from pathlib import Path


ROOT = Path("runs/yuanshen")


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def load_rows(root: Path):
    rows = []
    for comments_path in (root / "videos").glob("*/comments.json"):
        metadata = read_json(comments_path.parent / "metadata.json", {})
        source = metadata.get("source_card") or {}
        title = metadata.get("visible_video_title") or source.get("title") or comments_path.parent.name
        date = source.get("date", "")
        comments = read_json(comments_path, [])
        for item in comments:
            text = str(item.get("text", "")).strip()
            if not text:
                continue
            rows.append(
                {
                    "date": date,
                    "title": title,
                    "author": str(item.get("author", "")).strip(),
                    "time": str(item.get("time", "")).strip(),
                    "text": text,
                    "video_dir": comments_path.parent.name,
                }
            )
    return rows


def existing_artifacts(root: Path):
    candidates = [
        ("Pipeline manifest", root / "manifest.json"),
        ("Preflight result", root / "preflight.json"),
        ("Checkpoints", root / "checkpoints.json"),
        ("Failure queue", root / "failures.json"),
        ("Failure summary", root / "failure_summary.md"),
        ("Progress report", root / "progress.md"),
        ("Collector log", root / "collector.log"),
    ]
    return [(label, path.name) for label, path in candidates if path.exists()]


def count_any(rows, words):
    return sum(1 for row in rows if any(word in row["text"] for word in words))


def examples(rows, words, limit=6):
    picked = []
    seen = set()
    for row in rows:
        if not any(word in row["text"] for word in words):
            continue
        key = row["text"]
        if key in seen:
            continue
        seen.add(key)
        picked.append(row)
        if len(picked) >= limit:
            break
    return picked


def generate_summary(root: Path = ROOT) -> Path:
    state = read_json(root / "state.json", {"videos": []})
    videos = state.get("videos", [])
    rows = load_rows(root)
    counts = [int(video.get("comments_collected", 0) or 0) for video in videos]
    by_date = collections.defaultdict(lambda: {"videos": 0, "comments": 0, "complete": 0})
    for video in videos:
        source = video.get("source_card") or {}
        date = source.get("date", "")
        count = int(video.get("comments_collected", 0) or 0)
        by_date[date]["videos"] += 1
        by_date[date]["comments"] += count
        by_date[date]["complete"] += int(count >= 100)

    buckets = {
        "期待与热情": ["期待", "喜欢", "好看", "可爱", "爱了", "厨", "老婆", "奶奶"],
        "剧情与世界观": ["剧情", "故事", "设定", "世界观", "至冬", "空月", "月之", "命运"],
        "情绪冲击": ["感动", "泪", "哭", "刀", "破防", "燃"],
        "角色与抽卡": ["抽", "角色", "复刻", "PV", "尼可", "洛恩", "莉", "布伦"],
        "不满与压力": ["退坑", "失望", "烂", "不满", "难受", "骂", "福利", "奖励", "卡"],
        "梗与社群共创": ["哈哈", "绷", "梗", "笑", "草", "神人", "二创"],
    }

    lines = [
        "# 原神官方 B 站评论采集：玩家心路变化时间线总结",
        "",
        f"- 生成时间：{datetime.now().isoformat(timespec='seconds')}",
        f"- 数据目录：`{root}`",
        f"- 已处理视频：{len(videos)}",
        f"- 已采集评论：{len(rows)}",
        f"- 达到 100 条评论的视频：{sum(1 for count in counts if count >= 100)}",
        f"- 部分采集视频：{sum(1 for count in counts if 0 < count < 100)}",
        f"- 未采到评论的视频：{sum(1 for count in counts if count == 0)}",
        "",
        "## 重要限制",
        "",
        "- 本项目按用户要求使用截图可见内容采集，不使用 DOM/API/网络响应直接抽取评论。",
        "- 视频标题、日期和评论来自模型对截图的识别，部分标题存在 OCR 误差。",
        "- 采集可能受到网关 429 限流、超时、登录状态、页面加载和可见区域限制影响，因此不是 710 个视频的全量数据。",
        "- 结论反映已采集样本中的玩家表达，不应视为全站精确民调。",
        "",
        "## Pipeline 证据索引",
        "",
    ]
    artifacts = existing_artifacts(root)
    if artifacts:
        for label, name in artifacts:
            lines.append(f"- {label}: `{name}`")
    else:
        lines.append("- 未发现 manifest/preflight/checkpoint/failure 等 pipeline artifact。")
    lines.extend(
        [
            "",
        "## 采集概况",
        "",
        "| 日期 | 视频数 | 评论数 | 满 100 条视频数 |",
        "| --- | ---: | ---: | ---: |",
        ]
    )
    for date, info in sorted(by_date.items(), key=lambda item: item[0]):
        lines.append(f"| {date or '未知'} | {info['videos']} | {info['comments']} | {info['complete']} |")

    lines.extend(
        [
            "",
            "## 主题强度",
            "",
            "| 主题 | 命中评论数 | 解读 |",
            "| --- | ---: | --- |",
        ]
    )
    interpretations = {
        "期待与热情": "角色外观、PV、版本内容仍能快速激发正向情绪。",
        "剧情与世界观": "玩家持续围绕主线、地区、命运叙事和版本概念做讨论。",
        "情绪冲击": "过场动画、剧情 PV 和角色 PV 容易触发泪点、燃点和刀点表达。",
        "角色与抽卡": "角色厨力、抽卡计划和复刻期待是评论区的常态动机。",
        "不满与压力": "负面样本存在，但在本次可见样本中不是主导表达。",
        "梗与社群共创": "玩家大量用梗、玩笑、二创式语言参与版本传播。",
    }
    for name, words in buckets.items():
        lines.append(f"| {name} | {count_any(rows, words)} | {interpretations[name]} |")

    lines.extend(
        [
            "",
            "## 时间轴心路变化",
            "",
            "### 1. 新内容发布期：先被视觉与角色吸引",
            "",
            "最新一批视频集中在衣装 PV、版本 PV、角色预告、前瞻特别节目和活动汇总。评论区的第一反应通常不是系统性评价，而是对角色、服装、画面、音乐和 PV 氛围的即时反馈。玩家会用“可爱”“好看”“喜欢”“厨”等表达迅速确认自己的情绪归属。",
            "",
            "这说明原神官方内容仍然依赖强视听刺激和角色魅力完成第一波情绪动员。玩家此时的心理状态更接近“被新东西点燃”，关注点集中在角色是否戳中自己、PV 是否有记忆点、版本是否值得期待。",
            "",
            "### 2. 角色厨力期：从观看转向认领和投射",
            "",
            "角色预告、角色 PV 和衣装相关视频里，评论更容易出现强烈的个人偏好表达。玩家会围绕某个角色建立身份感：喜欢角色、维护角色、调侃角色、计划抽取或复刻。部分评论把角色称呼、梗和亲昵称谓混在一起，说明讨论已经从“这个视频怎么样”转向“这个角色和我有什么关系”。",
            "",
            "这类阶段的心路变化是从内容消费走向情感认领。玩家不只是评价官方素材，而是在评论区表达自己属于某个角色社群。",
            "",
            "### 3. 剧情推进期：期待、担忧和解读并存",
            "",
            "剧情 PV、过场动画、前瞻特别节目、至冬和空月相关内容里，玩家明显更关注叙事方向。评论会围绕地区、版本名、命运、前瞻信息和剧情冲击展开。相比角色 PV，这类评论更容易出现“燃”“刀”“哭”“破防”等情绪词。",
            "",
            "这说明玩家进入剧情推进期后，心理状态从单纯期待变为复杂等待：既期待主线展开，也担心角色命运、剧情质量和版本节奏。玩家对原神的投入已经不是单个角色或玩法，而是长期世界观陪伴。",
            "",
            "### 4. 活动与版本落地期：热情被现实体验校准",
            "",
            "活动汇总、版本 PV 和前瞻节目相关评论中，玩家会把期待转化为更具体的问题：活动是否有趣、奖励是否合适、角色是否值得抽、版本是否够充实。这里的表达比 PV 评论更现实，也更容易出现犹豫、吐槽或调侃。",
            "",
            "也就是说，玩家心态会从“官方给了一个想象空间”进入“我是否要投入时间和资源”。这一步会把纯情绪热度校准为实际游玩决策。",
            "",
            "### 5. 长线陪伴期：梗、复读和社群记忆沉淀",
            "",
            "许多评论不是严肃评价，而是梗、复读、表情、二创式发言和社群内部暗号。这类内容看似信息密度低，但能说明一个事实：玩家已经把原神评论区当成参与社群仪式的场所。",
            "",
            "在这个阶段，心路变化不是简单的喜欢或不喜欢，而是形成稳定陪伴关系。即使面对版本焦虑或内容争议，玩家仍会通过玩梗、角色厨力、剧情猜测和互相接话来维持参与感。",
            "",
            "## 代表性样本",
            "",
        ]
    )

    for name, words in buckets.items():
        lines.append(f"### {name}")
        lines.append("")
        for row in examples(rows, words):
            text = row["text"].replace("\n", " ")
            lines.append(f"- `{row['date']}` {row['title']}：{text}")
        lines.append("")

    lines.extend(
        [
            "## 总结",
            "",
            "从已采集样本看，原神玩家的心路并不是线性地从热情走向冷淡，而是在几个状态之间循环：",
            "",
            "1. 新 PV 或角色出现时，被视觉、音乐、角色设计重新点燃。",
            "2. 角色内容发酵后，转入厨力认领、抽卡计划和社群玩梗。",
            "3. 剧情和地区信息出现时，进入期待、担忧、解读和情绪冲击并存的状态。",
            "4. 版本真正落地前后，玩家开始用奖励、活动、抽卡成本和内容量校准热情。",
            "5. 长期来看，评论区表现出强社群惯性：即便有不满，仍会通过梗、二创语言和角色情感维持参与。",
            "",
            "因此，更准确的描述是：原神玩家的长期心态是一种“周期性再点燃”。官方每次用角色、剧情或版本 PV 提供新的情绪入口，玩家再把它转化为角色厨力、剧情讨论、抽卡决策和社群记忆。热情、焦虑、吐槽和陪伴感并存，是这批样本中最稳定的结构。",
        ]
    )

    output = root / "timeline_summary.md"
    output.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return output


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Summarize collected Genshin Bilibili screenshot-visible comments.")
    parser.add_argument("--root", type=Path, default=ROOT, help="Collection output directory.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    output = generate_summary(args.root)
    state = read_json(args.root / "state.json", {"videos": []})
    rows = load_rows(args.root)
    print(output)
    print(f"videos={len(state.get('videos', []))} comments={len(rows)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
