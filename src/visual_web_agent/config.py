from __future__ import annotations

import os

from openai import OpenAI


DEFAULT_MODEL = "gpt-4.1-mini"
DEFAULT_OPENAI_TIMEOUT_SECONDS = 60.0


def hydrate_openai_env_from_user() -> None:
    """Populate process env from Windows user env when the current shell lacks it."""
    for name in ("OPENAI_API_KEY", "OPENAI_BASE_URL", "OPENAI_MODEL", "OPENAI_TIMEOUT_SECONDS"):
        if os.environ.get(name):
            continue
        value = os.popen(
            f'powershell -NoProfile -Command "[Environment]::GetEnvironmentVariable(\'{name}\', \'User\')"'
        ).read().strip()
        if value:
            os.environ[name] = value


def default_model() -> str:
    return os.environ.get("OPENAI_MODEL", DEFAULT_MODEL)


def require_openai_api_key(api_key: str | None = None) -> str:
    resolved = api_key or os.environ.get("OPENAI_API_KEY")
    if not resolved:
        raise RuntimeError(
            "OPENAI_API_KEY is not set. Set it in the current shell before running the agent."
        )
    return resolved


def openai_timeout_seconds() -> float:
    raw = os.environ.get("OPENAI_TIMEOUT_SECONDS")
    if not raw:
        return DEFAULT_OPENAI_TIMEOUT_SECONDS
    try:
        return float(raw)
    except ValueError as exc:
        raise RuntimeError("OPENAI_TIMEOUT_SECONDS must be a number.") from exc


def make_openai_client(api_key: str | None = None) -> OpenAI:
    kwargs = {
        "api_key": require_openai_api_key(api_key),
        "timeout": openai_timeout_seconds(),
    }
    base_url = os.environ.get("OPENAI_BASE_URL")
    if base_url:
        kwargs["base_url"] = base_url
    return OpenAI(**kwargs)
