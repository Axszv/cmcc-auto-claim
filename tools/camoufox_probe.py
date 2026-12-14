#!/usr/bin/env python3
"""用 camoufox 探测被瑞数 WAF 拦死的北京移动活动页。

camoufox 是 Firefox 内核的反检测浏览器，指纹比 Chromium+stealth 干净得多。
先跑这个脚本确认页面能不能正常渲染，再决定要不要接进主流程。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "tools" / "out"
PROFILE = ROOT / ".camoufox-profile"
OUT.mkdir(parents=True, exist_ok=True)

TARGET = "https://service.bj.10086.cn/nwt/portal/tyFreeProPage"


def main() -> int:
    from camoufox.sync_api import Camoufox

    stats: dict[str, int] = {}
    logs: list[str] = []

    with Camoufox(
        headless=False,
        persistent_context=True,
        user_data_dir=str(PROFILE),
        humanize=True,
        locale="zh-CN",
        os="windows",
    ) as ctx:
        page = ctx.pages[0] if getattr(ctx, "pages", None) else ctx.new_page()

        def on_response(resp):
            stats[str(resp.status)] = stats.get(str(resp.status), 0) + 1

        page.on("response", on_response)
        page.on("console", lambda m: logs.append(f"[{m.type}] {m.text[:200]}"))
        page.on("pageerror", lambda e: logs.append(f"[pageerror] {str(e)[:300]}"))

        page.goto(TARGET, wait_until="domcontentloaded", timeout=90000)
        page.wait_for_timeout(12000)

        shot = OUT / "camoufox_bj.png"
        page.screenshot(path=str(shot), full_page=False)

        try:
            text = page.inner_text("body", timeout=8000)
        except Exception:
            text = ""

        report = {
            "url": page.url,
            "title": page.title(),
            "status_counts": stats,
            "text": text[:3000],
            "logs": logs[-40:],
            "screenshot": str(shot),
        }
        (OUT / "camoufox_bj.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(json.dumps({k: report[k] for k in ("url", "title", "status_counts")},
                         ensure_ascii=False, indent=2))
        print("text_len", len(text))
        return 0


if __name__ == "__main__":
    sys.exit(main())
