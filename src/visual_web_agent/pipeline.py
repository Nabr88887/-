from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .agent import project_root


@dataclass(frozen=True)
class PipelineManifest:
    path: Path
    data: dict[str, Any]

    @property
    def name(self) -> str:
        return str(self.data["name"])

    @property
    def output_dir(self) -> Path:
        raw = Path(str(self.data["output"]["root"]))
        if raw.is_absolute():
            return raw
        return project_root() / raw


def load_manifest(path: Path) -> PipelineManifest:
    data = json.loads(path.read_text(encoding="utf-8"))
    manifest = PipelineManifest(path=path, data=data)
    validate_manifest(manifest)
    return manifest


def validate_manifest(manifest: PipelineManifest) -> None:
    data = manifest.data
    required_top = ["name", "target", "collection", "runtime", "output"]
    missing = [key for key in required_top if key not in data]
    if missing:
        raise ValueError(f"Manifest missing required sections: {', '.join(missing)}")
    if not data["target"].get("start_url"):
        raise ValueError("Manifest target.start_url is required.")
    if not data["output"].get("root"):
        raise ValueError("Manifest output.root is required.")
    if int(data["collection"].get("comments_per_video", 0)) <= 0:
        raise ValueError("Manifest collection.comments_per_video must be positive.")


def prepare_run_directory(manifest: PipelineManifest, output_override: Path | None = None) -> Path:
    output_dir = output_override or manifest.output_dir
    output_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(manifest.path, output_dir / "manifest.json")
    return output_dir


def pipeline_path(name_or_path: str) -> Path:
    candidate = Path(name_or_path)
    if candidate.exists():
        return candidate
    root = project_root()
    for suffix in (".json", ""):
        path = root / "pipelines" / f"{name_or_path}{suffix}"
        if path.exists():
            return path
    raise FileNotFoundError(f"Pipeline manifest not found: {name_or_path}")
