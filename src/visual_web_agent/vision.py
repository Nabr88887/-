from __future__ import annotations

import base64
from pathlib import Path

from .config import default_model, make_openai_client


DEFAULT_QUESTION = (
    "Analyze this webpage screenshot. Summarize the visible content, identify "
    "important facts, visible UI state, likely purpose of the page, and any "
    "notable limitations caused by the screenshot."
)


def encode_png_data_url(path: Path) -> str:
    image_bytes = path.read_bytes()
    encoded = base64.b64encode(image_bytes).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def analyze_screenshot(
    screenshot_path: Path,
    *,
    question: str = DEFAULT_QUESTION,
    model: str | None = None,
    api_key: str | None = None,
) -> str:
    resolved_model = model or default_model()
    client = make_openai_client(api_key)
    image_url = encode_png_data_url(screenshot_path)

    response = client.responses.create(
        model=resolved_model,
        input=[
            {
                "role": "user",
                "content": [
                    {"type": "input_text", "text": question},
                    {"type": "input_image", "image_url": image_url},
                ],
            }
        ],
    )

    output_text = getattr(response, "output_text", None)
    if output_text:
        return output_text.strip()

    chunks: list[str] = []
    for item in getattr(response, "output", []) or []:
        for content in getattr(item, "content", []) or []:
            text = getattr(content, "text", None)
            if text:
                chunks.append(text)
    return "\n".join(chunks).strip()
