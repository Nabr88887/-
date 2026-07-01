from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

from .agent import default_profile_dir, project_root
from .checkpoint import write_json
from .config import default_model, make_openai_client
from .visual_loop import encode_image, parse_json_object


BILIBILI_LOGIN_PROMPT = """You inspect a Bilibili screenshot only.

Return exactly one JSON object:
{
  "login_likely": true,
  "visible_evidence": "short visible evidence",
  "blocked_or_limited": ""
}

Rules:
- Use only visible screenshot evidence.
- login_likely should be true when an avatar, logged-in navigation, personal message count, or account UI is visible.
- login_likely should be false when a login button, login modal, CAPTCHA, risk prompt, or anonymous-only UI is visible.
- If CAPTCHA, risk control, load failure, or access limitation is visible, describe it in blocked_or_limited.
"""


def check_openai_gateway(model: str | None = None) -> dict[str, Any]:
    result: dict[str, Any] = {
        "name": "openai_gateway",
        "ok": False,
        "model": model or default_model(),
        "base_url_set": bool(os.environ.get("OPENAI_BASE_URL")),
    }
    try:
        client = make_openai_client()
        response = client.responses.create(
            model=result["model"],
            input="Reply with OK only.",
        )
        result["ok"] = bool((getattr(response, "output_text", "") or "").strip())
    except Exception as exc:
        result["error_type"] = exc.__class__.__name__
        result["error"] = str(exc)
    return result


def check_bilibili_login_screenshot(
    *,
    output_dir: Path,
    start_url: str,
    model: str | None = None,
    require_login: bool = True,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "name": "bilibili_login_screenshot",
        "ok": False,
        "start_url": start_url,
    }
    preflight_dir = output_dir / "preflight"
    screenshot_path = preflight_dir / "bilibili-login.png"
    try:
        preflight_dir.mkdir(parents=True, exist_ok=True)
        os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(project_root() / ".playwright-browsers"))
        with sync_playwright() as p:
            context = p.chromium.launch_persistent_context(
                user_data_dir=str(default_profile_dir()),
                headless=True,
                viewport={"width": 1440, "height": 1200},
            )
            page = context.pages[0] if context.pages else context.new_page()
            try:
                page.goto(start_url, wait_until="domcontentloaded", timeout=60_000)
                page.wait_for_timeout(5_000)
                page.screenshot(path=str(screenshot_path), full_page=False)
                result["final_url"] = page.url
            finally:
                context.close()
        response = make_openai_client().responses.create(
            model=model or default_model(),
            input=[
                {
                    "role": "system",
                    "content": [{"type": "input_text", "text": BILIBILI_LOGIN_PROMPT}],
                },
                {
                    "role": "user",
                    "content": [
                        {"type": "input_text", "text": "Bilibili login preflight screenshot."},
                        {"type": "input_image", "image_url": encode_image(screenshot_path)},
                    ],
                },
            ],
        )
        text = getattr(response, "output_text", None) or ""
        parsed = parse_json_object(text)
        result.update(
            {
                "screenshot": str(screenshot_path.relative_to(output_dir)),
                "login_likely": bool(parsed.get("login_likely")),
                "visible_evidence": str(parsed.get("visible_evidence", "")),
                "blocked_or_limited": str(parsed.get("blocked_or_limited", "")),
            }
        )
        result["ok"] = bool(result["login_likely"]) if require_login else True
    except Exception as exc:
        result["error_type"] = exc.__class__.__name__
        result["error"] = str(exc)
        if screenshot_path.exists():
            result["screenshot"] = str(screenshot_path.relative_to(output_dir))
    return result


def run_preflight(
    *,
    output_dir: Path,
    model: str | None = None,
    require_gateway: bool = True,
    bilibili_login_check: bool = False,
    bilibili_start_url: str | None = None,
    require_bilibili_login: bool = True,
) -> dict[str, Any]:
    root = project_root()
    checks: list[dict[str, Any]] = []

    profile_dir = default_profile_dir()
    checks.append(
        {
            "name": "browser_profile",
            "ok": profile_dir.exists(),
            "path": str(profile_dir),
        }
    )
    browsers_dir = root / ".playwright-browsers"
    checks.append(
        {
            "name": "playwright_browsers",
            "ok": browsers_dir.exists(),
            "path": str(browsers_dir),
        }
    )
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        probe = output_dir / ".write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        output_ok = True
        output_error = ""
    except Exception as exc:
        output_ok = False
        output_error = f"{exc.__class__.__name__}: {exc}"
    checks.append(
        {
            "name": "output_writable",
            "ok": output_ok,
            "path": str(output_dir),
            "error": output_error,
        }
    )
    checks.append(
        {
            "name": "openai_api_key_present",
            "ok": bool(os.environ.get("OPENAI_API_KEY")),
            "value": "<set>" if os.environ.get("OPENAI_API_KEY") else "<missing>",
        }
    )
    if require_gateway:
        checks.append(check_openai_gateway(model))
    if bilibili_login_check:
        checks.append(
            check_bilibili_login_screenshot(
                output_dir=output_dir,
                start_url=bilibili_start_url or "https://www.bilibili.com/",
                model=model,
                require_login=require_bilibili_login,
            )
        )

    prior_log = output_dir / "collector.log"
    prior_text = prior_log.read_text(encoding="utf-8", errors="ignore") if prior_log.exists() else ""
    checks.append(
        {
            "name": "prior_rate_limit_warning",
            "ok": True,
            "warning": "prior rate limits found" if "429" in prior_text or "rate limit" in prior_text.lower() else "",
        }
    )

    result = {
        "ok": all(check.get("ok") for check in checks if check["name"] != "prior_rate_limit_warning"),
        "checks": checks,
    }
    write_json(output_dir / "preflight.json", result)
    return result
