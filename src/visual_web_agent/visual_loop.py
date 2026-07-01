from __future__ import annotations

import base64
import json
import os
import re
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from playwright.async_api import async_playwright

from .agent import default_profile_dir, project_root
from .browser import validate_url
from .config import default_model, make_openai_client


DEFAULT_MODEL = default_model()
DEFAULT_BROWSERS_PATH = project_root() / ".playwright-browsers"


@dataclass
class VisualStep:
    index: int
    screenshot: str
    action: dict[str, Any]


@dataclass
class VisualTaskResult:
    output_dir: Path
    report_path: Path
    steps_path: Path
    steps: list[VisualStep]


ACTION_PROMPT = """You are controlling a browser using screenshots only.

You cannot inspect DOM, HTML, network responses, cookies, local files, or hidden page data.
You may only use what is visible in the screenshot.

Return exactly one JSON object, with no Markdown fences:

{
  "observation": "short description of what is visible",
  "action": "click | type | press | scroll | wait | done",
  "x": 0,
  "y": 0,
  "text": "",
  "key": "",
  "delta_y": 0,
  "extracted": [],
  "final_report": ""
}

Action rules:
- click: provide x and y screenshot coordinates.
- type: provide text to type into the focused field.
- press: provide key, such as Enter, Escape, Tab, PageDown.
- scroll: provide delta_y. Positive scrolls down, negative scrolls up.
- wait: use when page content is still loading.
- done: use only when the task is complete. Put the final human-readable result in final_report.

When extracting information, only include text that is clearly visible in screenshots.
Put newly visible facts or comments in extracted before moving away from the screenshot.
Use recent action history and cumulative extracted items to avoid rereading the same text.
If information is not visible, navigate or scroll until it is visible.
If a login wall or access limitation is visible, report it instead of inventing data."""


KEY_ALIASES = {
    "ctrl": "Control",
    "control": "Control",
    "cmd": "Meta",
    "command": "Meta",
    "win": "Meta",
    "windows": "Meta",
    "esc": "Escape",
    "escape": "Escape",
    "enter": "Enter",
    "return": "Enter",
    "page down": "PageDown",
    "pagedown": "PageDown",
    "page up": "PageUp",
    "pageup": "PageUp",
    "space": "Space",
    "tab": "Tab",
    "backspace": "Backspace",
    "delete": "Delete",
}


def encode_image(path: Path) -> str:
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def parse_json_object(text: str) -> dict[str, Any]:
    stripped = text.strip()
    stripped = re.sub(r"^```(?:json)?", "", stripped).strip()
    stripped = re.sub(r"```$", "", stripped).strip()
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", stripped, flags=re.S)
        if not match:
            raise
        return json.loads(match.group(0))


def normalize_key(key: Any) -> str:
    raw = str(key or "Enter").strip()
    if not raw:
        return "Enter"
    parts = re.split(r"\s*\+\s*", raw)
    normalized = [KEY_ALIASES.get(part.lower(), part) for part in parts]
    return "+".join(normalized)


def write_steps(path: Path, steps: list[VisualStep]) -> None:
    path.write_text(
        json.dumps([asdict(step) for step in steps], ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


class VisualBrowserAgent:
    """Screenshot-only browser agent.

    The model sees screenshots and returns browser actions. The executor only
    clicks, types, presses keys, scrolls, waits, and saves screenshots.
    """

    def __init__(
        self,
        *,
        model: str | None = None,
        profile_dir: Path | None = None,
        output_dir: Path | None = None,
        viewport_width: int = 1440,
        viewport_height: int = 1200,
    ) -> None:
        self.model = model or DEFAULT_MODEL
        self.profile_dir = profile_dir or default_profile_dir()
        self.output_dir = output_dir or self._default_output_dir()
        self.viewport_width = viewport_width
        self.viewport_height = viewport_height
        self.client = make_openai_client()

    def _default_output_dir(self) -> Path:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        return project_root() / "runs" / f"visual-task-{stamp}"

    def decide_action(
        self,
        *,
        task: str,
        step_index: int,
        screenshot_path: Path,
        prior_steps: list[VisualStep],
    ) -> dict[str, Any]:
        history = [
            {
                "index": step.index,
                "action": step.action,
            }
            for step in prior_steps[-10:]
        ]
        extracted_items: list[Any] = []
        for step in prior_steps:
            extracted = step.action.get("extracted", [])
            if isinstance(extracted, list):
                extracted_items.extend(extracted)
        prompt = f"""Task:
{task}

Viewport:
{self.viewport_width} x {self.viewport_height}

Current step:
{step_index}

Recent action history:
{json.dumps(history, ensure_ascii=False, indent=2)}

Cumulative extracted items:
{json.dumps(extracted_items[-40:], ensure_ascii=False, indent=2)}

Choose the next single browser action from the current screenshot."""

        response = self.client.responses.create(
            model=self.model,
            input=[
                {
                    "role": "system",
                    "content": [{"type": "input_text", "text": ACTION_PROMPT}],
                },
                {
                    "role": "user",
                    "content": [
                        {"type": "input_text", "text": prompt},
                        {"type": "input_image", "image_url": encode_image(screenshot_path)},
                    ],
                },
            ],
        )
        text = getattr(response, "output_text", None)
        if not text:
            chunks: list[str] = []
            for item in getattr(response, "output", []) or []:
                for content in getattr(item, "content", []) or []:
                    value = getattr(content, "text", None)
                    if value:
                        chunks.append(value)
            text = "\n".join(chunks)
        return parse_json_object(text or "{}")

    async def execute_action(self, page, action: dict[str, Any]) -> bool:
        name = str(action.get("action", "")).lower()
        if name == "click":
            await page.mouse.click(float(action.get("x", 0)), float(action.get("y", 0)))
            await page.wait_for_timeout(800)
            return False
        if name == "type":
            await page.keyboard.type(str(action.get("text", "")), delay=30)
            await page.wait_for_timeout(500)
            return False
        if name == "press":
            await page.keyboard.press(normalize_key(action.get("key", "Enter")))
            await page.wait_for_timeout(1_000)
            return False
        if name == "scroll":
            await page.mouse.wheel(0, int(action.get("delta_y", 700)))
            await page.wait_for_timeout(1_000)
            return False
        if name == "wait":
            await page.wait_for_timeout(1_500)
            return False
        if name == "done":
            return True
        raise ValueError(f"Unknown visual action: {name}")

    async def run(
        self,
        *,
        start_url: str,
        task: str,
        max_steps: int = 40,
        headed: bool = False,
        allow_private_network: bool = False,
    ) -> VisualTaskResult:
        validate_url(start_url, allow_private_network=allow_private_network)
        os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(DEFAULT_BROWSERS_PATH))
        self.output_dir.mkdir(parents=True, exist_ok=True)
        steps_path = self.output_dir / "visual_steps.json"
        report_path = self.output_dir / "visual_report.md"
        steps: list[VisualStep] = []
        final_report = ""

        async with async_playwright() as p:
            context = await p.chromium.launch_persistent_context(
                user_data_dir=str(self.profile_dir),
                headless=not headed,
                viewport={"width": self.viewport_width, "height": self.viewport_height},
            )
            page = context.pages[0] if context.pages else await context.new_page()
            try:
                await page.goto(start_url, wait_until="domcontentloaded", timeout=60_000)
                await page.wait_for_timeout(2_000)
                for index in range(1, max_steps + 1):
                    screenshot_path = self.output_dir / f"step-{index:03d}.png"
                    await page.screenshot(path=str(screenshot_path), full_page=False)
                    try:
                        action = self.decide_action(
                            task=task,
                            step_index=index,
                            screenshot_path=screenshot_path,
                            prior_steps=steps,
                        )
                    except Exception as exc:
                        final_report = (
                            "The visual task stopped because the model call failed.\n\n"
                            f"Last screenshot: {screenshot_path}\n"
                            f"Error: {exc.__class__.__name__}: {exc}"
                        )
                        action = {
                            "observation": "The screenshot was captured, but the model call failed.",
                            "action": "done",
                            "final_report": final_report,
                        }
                    step = VisualStep(
                        index=index,
                        screenshot=str(screenshot_path),
                        action=action,
                    )
                    steps.append(step)
                    write_steps(steps_path, steps)
                    try:
                        is_done = await self.execute_action(page, action)
                    except Exception as exc:
                        final_report = (
                            "The visual task stopped because browser action execution failed.\n\n"
                            f"Last screenshot: {screenshot_path}\n"
                            f"Action: {json.dumps(action, ensure_ascii=False)}\n"
                            f"Error: {exc.__class__.__name__}: {exc}"
                        )
                        action["execution_error"] = f"{exc.__class__.__name__}: {exc}"
                        action["action"] = "done"
                        write_steps(steps_path, steps)
                        break
                    if context.pages and context.pages[-1] is not page:
                        page = context.pages[-1]
                        await page.bring_to_front()
                        await page.wait_for_timeout(1_500)
                    if is_done:
                        final_report = str(action.get("final_report", "")).strip()
                        break
            finally:
                await context.close()

        write_steps(steps_path, steps)
        if not final_report:
            final_report = (
                "The visual task stopped before the model returned a done action.\n\n"
                f"Steps completed: {len(steps)}"
            )
        report_path.write_text(final_report + "\n", encoding="utf-8")
        return VisualTaskResult(
            output_dir=self.output_dir,
            report_path=report_path,
            steps_path=steps_path,
            steps=steps,
        )
