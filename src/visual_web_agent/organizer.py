from __future__ import annotations

from .config import default_model, make_openai_client


DEFAULT_ORGANIZER_INSTRUCTION = """You organize visual webpage analysis for a human reviewer.

Return a concise Markdown report with these sections:

# Page Brief

## What This Page Is
One short paragraph.

## Key Visible Facts
Bullets for concrete visible facts only.

## Important UI / Content
Bullets for visible navigation, calls to action, forms, tables, charts, media, or notices.

## Possible Limitations
Bullets for anything uncertain because of viewport, loading state, overlays, truncated content, or visual ambiguity.

## Suggested Next Check
One to three concrete checks the user may want next.

Do not invent information that is not supported by the visual analysis."""


def organize_analysis(
    raw_analysis: str,
    *,
    url: str,
    title: str,
    question: str,
    model: str | None = None,
    api_key: str | None = None,
    instruction: str = DEFAULT_ORGANIZER_INSTRUCTION,
) -> str:
    resolved_model = model or default_model()
    client = make_openai_client(api_key)
    prompt = f"""URL: {url}
Page title: {title or "(unknown)"}
Original user question: {question}

Raw visual sub-agent analysis:
{raw_analysis}
"""

    response = client.responses.create(
        model=resolved_model,
        input=[
            {
                "role": "system",
                "content": [{"type": "input_text", "text": instruction}],
            },
            {
                "role": "user",
                "content": [{"type": "input_text", "text": prompt}],
            },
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
