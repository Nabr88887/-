from __future__ import annotations

import json
import os
from pathlib import Path

from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parent
URL = "https://www.bilibili.com/video/BV11BDhBsEXV/?spm_id_from=333.1387.upload.video_card.click&vd_source=69c833c5201dbf26a2dcfbcc7a53be01"


def main() -> int:
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(ROOT / ".playwright-browsers"))
    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=str(ROOT / "browser-profile"),
            headless=True,
            viewport={"width": 1440, "height": 1800},
        )
        page = context.pages[0] if context.pages else context.new_page()
        page.goto(URL, wait_until="domcontentloaded", timeout=60_000)
        page.wait_for_timeout(4_000)
        for y in [0.25, 0.45, 0.65, 0.85, 1.0]:
            page.evaluate(f"window.scrollTo(0, document.body.scrollHeight * {y})")
            page.wait_for_timeout(1_500)
        data = page.evaluate(
            r"""
            () => {
              const clean = (v) => (v || '').replace(/\s+/g, ' ').trim();
              const wanted = ['你猜我的评论区', '进来来和UP唠会嗑呗', '回复', '点击查看'];
              const matches = [];
              for (const e of document.querySelectorAll('body *')) {
                const text = clean(e.innerText || e.textContent || '');
                if (!text) continue;
                const rect = e.getBoundingClientRect();
                const hit = wanted.some((w) => text.includes(w));
                const cls = String(e.className || '');
                const likely = /reply|comment|bili|list|item|content|note|user|name/i.test(cls + ' ' + e.id + ' ' + e.tagName);
                if (hit || likely) {
                  matches.push({
                    tag: e.tagName,
                    id: e.id || '',
                    cls: cls.slice(0, 120),
                    text: text.slice(0, 220),
                    rect: {x: Math.round(rect.x), y: Math.round(rect.y), w: Math.round(rect.width), h: Math.round(rect.height)}
                  });
                }
              }
              return {
                url: location.href,
                bodyTextLength: clean(document.body.innerText).length,
                bodyHas: Object.fromEntries(wanted.map((w) => [w, clean(document.body.innerText).includes(w)])),
                matches: matches.slice(0, 200),
              };
            }
            """
        )
        out = ROOT / "runs" / "yuanshen" / "dom_probe" / "probe.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        print(out)
        print(json.dumps({k: data[k] for k in ["url", "bodyTextLength", "bodyHas"]}, ensure_ascii=False))
        context.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
