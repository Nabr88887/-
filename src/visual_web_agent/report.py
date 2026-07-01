from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .browser import BrowserCapture


def write_report(
    output_dir: Path,
    *,
    capture: BrowserCapture,
    analysis: str,
    raw_analysis: str | None,
    model: str,
    organizer_model: str | None,
    question: str,
) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    analysis_path = output_dir / "analysis.md"
    raw_analysis_path = output_dir / "raw_analysis.md"
    metadata_path = output_dir / "metadata.json"

    analysis_path.write_text(analysis + "\n", encoding="utf-8")
    if raw_analysis is not None:
        raw_analysis_path.write_text(raw_analysis + "\n", encoding="utf-8")

    metadata: dict[str, Any] = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "model": model,
        "organizer_model": organizer_model,
        "question": question,
        "outputs": {
            "analysis_path": str(analysis_path),
            "raw_analysis_path": str(raw_analysis_path) if raw_analysis is not None else None,
        },
        "capture": {
            **asdict(capture),
            "screenshot_path": str(capture.screenshot_path),
        },
    }
    metadata_path.write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return analysis_path, metadata_path
