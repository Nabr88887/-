from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .browser import BrowserCapture, capture_page
from .config import default_model
from .organizer import organize_analysis
from .report import write_report
from .vision import DEFAULT_QUESTION, analyze_screenshot


def project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def default_output_dir() -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return project_root() / "runs" / stamp


def default_profile_dir() -> Path:
    return project_root() / "browser-profile"


@dataclass(frozen=True)
class VisualWebAgentResult:
    output_dir: Path
    screenshot_path: Path
    raw_analysis_path: Path
    analysis_path: Path
    metadata_path: Path
    capture: BrowserCapture


class VisualWebAgent:
    """High-level wrapper for the browser, vision, organizer, and report steps."""

    def __init__(
        self,
        *,
        model: str | None = None,
        organizer_model: str | None = None,
        output_dir: Path | None = None,
        profile_dir: Path | None = None,
        use_profile: bool = True,
    ) -> None:
        self.model = model or default_model()
        self.organizer_model = organizer_model or os.environ.get("OPENAI_ORGANIZER_MODEL")
        self.output_dir = output_dir
        self.profile_dir = profile_dir or default_profile_dir()
        self.use_profile = use_profile

    async def analyze(
        self,
        url: str,
        *,
        question: str = DEFAULT_QUESTION,
        full_page: bool = False,
        allow_private_network: bool = False,
        organize: bool = True,
        wait_until: str = "networkidle",
        timeout_ms: int = 30_000,
        settle_ms: int = 1_000,
        viewport_width: int = 1440,
        viewport_height: int = 1200,
    ) -> VisualWebAgentResult:
        output_dir = self.output_dir or default_output_dir()
        screenshot_path = output_dir / "screenshot.png"

        capture = await capture_page(
            url,
            screenshot_path,
            allow_private_network=allow_private_network,
            profile_dir=self.profile_dir if self.use_profile else None,
            headless=True,
            full_page=full_page,
            wait_until=wait_until,
            timeout_ms=timeout_ms,
            settle_ms=settle_ms,
            viewport_width=viewport_width,
            viewport_height=viewport_height,
        )

        raw_analysis = analyze_screenshot(
            capture.screenshot_path,
            question=question,
            model=self.model,
        )

        resolved_organizer_model = None
        analysis = raw_analysis
        if organize:
            resolved_organizer_model = self.organizer_model or self.model
            analysis = organize_analysis(
                raw_analysis,
                url=capture.final_url,
                title=capture.title,
                question=question,
                model=resolved_organizer_model,
            )

        analysis_path, metadata_path = write_report(
            output_dir,
            capture=capture,
            analysis=analysis,
            raw_analysis=raw_analysis,
            model=self.model,
            organizer_model=resolved_organizer_model,
            question=question,
        )

        return VisualWebAgentResult(
            output_dir=output_dir,
            screenshot_path=capture.screenshot_path,
            raw_analysis_path=output_dir / "raw_analysis.md",
            analysis_path=analysis_path,
            metadata_path=metadata_path,
            capture=capture,
        )
