from __future__ import annotations

import argparse
import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from yuanshen_collect import DEFAULT_OUT_DIR, YuanshenCollector


def read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Canonicalize existing yuanshen collection state by BVID.")
    parser.add_argument("--root", type=Path, default=DEFAULT_OUT_DIR)
    args = parser.parse_args()

    state_path = args.root / "state.json"
    before = read_json(state_path, {"videos": []})
    backup = args.root / f"state.backup-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
    if state_path.exists():
        shutil.copyfile(state_path, backup)

    collector = YuanshenCollector(
        out_dir=args.root,
        deadline=datetime.now(),
        max_videos=0,
        comments_per_video=100,
    )
    collector.canonicalize_state()
    collector.save_state()
    after = read_json(state_path, {"videos": []})

    print(f"backup={backup}")
    print(f"videos_before={len(before.get('videos', []))}")
    print(f"videos_after={len(after.get('videos', []))}")
    print(f"invalid_clicks={len(after.get('invalid_video_clicks', []))}")
    print(f"visited_bvids={len(after.get('visited_bvids', []))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
