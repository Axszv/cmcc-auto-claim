#!/usr/bin/env python3
"""用 camoufox（Firefox 内核反检测浏览器）跑网龄页面。

用于验证 2GB 券的「领取失败」是否是 Chromium 指纹被风控导致。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "tools" / "out"
EXE = ROOT / ".camoufox-bin" / "extract" / "camoucat.exe"
PROFILE = ROOT / ".camoufox-profile"

AGE_URL = "https://dev.coc.10086.cn/coc/web6/ageFeedbackV2/?pageId=1879720710683729920&channelId=P00000002407"


def main() -> int:
    from camoufox.sync_api import Camoufox

    OUT.mkdir(parents=True, exist_ok=True)
    stats: dict[str, int] = {}
    logs: list[str] = []

    with Camoufox(
        executable_path=str(EXE),
        headless=False,
        persistent_context=True,
        user_data_dir=str(PROFILE),
        humanize=True,
        locale="zh-CN",
        os="windows",
        block_webgl=True,  # 跳过 WebGL 探测（本机探测会超时）
    ) as ctx:
        print("[step] browser up", flush=True)
        pages = getattr(ctx, "pages", None)
        page = pages[0] if pages else ctx.new_page()
        print("[step] got page", flush=True)
        page.on("response", lambda r: stats.__setitem__(str(r.status), stats.get(str(r.status), 0) + 1))
        page.on("console", lambda m: logs.append(f"[{m.type}] {m.text[:160]}"))

        page.goto(AGE_URL, wait_until="domcontentloaded", timeout=90000)
        page.wait_for_timeout(10000)

        shot = OUT / "camoufox_age.png"
        page.screenshot(path=str(shot))
        try:
            text = page.inner_text("body")
        except Exception:
            text = ""

        report = {
            "url": page.url,
            "title": page.title(),
            "status_counts": stats,
            "text": text[:1200],
            "logs": logs[-25:],
            "screenshot": str(shot),
        }
        (OUT / "camoufox_age.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(json.dumps({k: report[k] for k in ("url", "title", "status_counts")},
                         ensure_ascii=False, indent=2))
        print("text_len", len(text))
        return 0


if __name__ == "__main__":
    sys.exit(main())
