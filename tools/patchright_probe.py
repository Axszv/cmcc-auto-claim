#!/usr/bin/env python3
"""用 patchright + 本机 Edge 探测瑞数防护页。

patchright 是 Playwright 的 CDP 补丁分支，抹掉了 Runtime.enable 等特征，
对瑞数这类「检测 CDP」的防护比原生 Playwright 有效。
不额外下载内核，直接用系统 Edge。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from patchright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "tools" / "out"
PROFILE = ROOT / ".edge-profile"
OUT.mkdir(parents=True, exist_ok=True)

TARGETS = {
    "bj_tyfree": "https://service.bj.10086.cn/nwt/portal/tyFreeProPage",
    "bj_sms": "https://service.bj.10086.cn/nwt/portal/mtSMSValidationV1",
    "age": "https://dev.coc.10086.cn/coc/web6/ageFeedbackV2/?pageId=1879720710683729920&channelId=P00000002407",
}


def main() -> int:
    which = sys.argv[1] if len(sys.argv) > 1 else "bj_tyfree"
    url = TARGETS.get(which, which)

    stats: dict[str, int] = {}
    logs: list[str] = []

    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE),
            channel="msedge",
            headless=False,
            viewport={"width": 1280, "height": 900},
            locale="zh-CN",
            timezone_id="Asia/Shanghai",
        )
        page = ctx.pages[0] if ctx.pages else ctx.new_page()

        page.on("response", lambda r: stats.__setitem__(str(r.status), stats.get(str(r.status), 0) + 1))
        page.on("console", lambda m: logs.append(f"[{m.type}] {m.text[:180]}"))
        page.on("pageerror", lambda e: logs.append(f"[pageerror] {str(e)[:250]}"))

        page.goto(url, wait_until="domcontentloaded", timeout=90000)
        page.wait_for_timeout(12000)

        shot = OUT / f"patchright_{which}.png"
        page.screenshot(path=str(shot), full_page=False)

        try:
            text = page.inner_text("body", timeout=8000)
        except Exception:
            text = ""

        report = {
            "target": which,
            "url": page.url,
            "title": page.title(),
            "status_counts": stats,
            "text": text[:3000],
            "logs": logs[-30:],
            "screenshot": str(shot),
        }
        (OUT / f"patchright_{which}.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(json.dumps({k: report[k] for k in ("url", "title", "status_counts")},
                         ensure_ascii=False, indent=2))
        print("text_len", len(text))
        print("screenshot", shot)
        ctx.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
