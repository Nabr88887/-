from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any


FAILURE_CATEGORIES = {
    "rate_limited",
    "timeout",
    "partial",
    "zero_comments",
    "blocked",
    "unknown",
}


def utcish_now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class CheckpointStore:
    def __init__(self, output_dir: Path) -> None:
        self.output_dir = output_dir
        self.checkpoints_path = output_dir / "checkpoints.json"
        self.failures_path = output_dir / "failures.json"

    def start_phase(self, phase: str, **details: Any) -> None:
        data = read_json(self.checkpoints_path, {"phases": []})
        data["phases"].append(
            {
                "phase": phase,
                "status": "running",
                "started_at": utcish_now(),
                "details": details,
            }
        )
        write_json(self.checkpoints_path, data)

    def complete_phase(self, phase: str, **details: Any) -> None:
        data = read_json(self.checkpoints_path, {"phases": []})
        for item in reversed(data["phases"]):
            if item.get("phase") == phase and item.get("status") == "running":
                item["status"] = "complete"
                item["finished_at"] = utcish_now()
                item.setdefault("details", {}).update(details)
                break
        else:
            data["phases"].append(
                {
                    "phase": phase,
                    "status": "complete",
                    "started_at": utcish_now(),
                    "finished_at": utcish_now(),
                    "details": details,
                }
            )
        write_json(self.checkpoints_path, data)

    def fail_phase(self, phase: str, error: str, **details: Any) -> None:
        data = read_json(self.checkpoints_path, {"phases": []})
        data["phases"].append(
            {
                "phase": phase,
                "status": "failed",
                "started_at": utcish_now(),
                "finished_at": utcish_now(),
                "error": error,
                "details": details,
            }
        )
        write_json(self.checkpoints_path, data)

    def add_failure(self, category: str, item: dict[str, Any]) -> None:
        resolved = category if category in FAILURE_CATEGORIES else "unknown"
        data = read_json(self.failures_path, {name: [] for name in sorted(FAILURE_CATEGORIES)})
        for name in FAILURE_CATEGORIES:
            data.setdefault(name, [])
        item = dict(item)
        item.setdefault("recorded_at", utcish_now())
        data[resolved].append(item)
        write_json(self.failures_path, data)


def classify_error(text: str) -> str:
    lowered = text.lower()
    if "429" in lowered or "rate" in lowered or "too many pending" in lowered:
        return "rate_limited"
    if "timeout" in lowered or "timed out" in lowered:
        return "timeout"
    if "login" in lowered or "captcha" in lowered or "risk" in lowered or "blocked" in lowered:
        return "blocked"
    return "unknown"
