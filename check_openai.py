from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from visual_web_agent.config import default_model, make_openai_client  # noqa: E402


def main() -> int:
    client = make_openai_client()
    response = client.responses.create(
        model=default_model(),
        input="Reply with OK only.",
    )
    print((response.output_text or "").strip())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
