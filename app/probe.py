#!/usr/bin/env python3
"""CM App UI 探测：把首页、登录页、网龄活动页的结构 dump 成 artifact。

CI 里第一次跑这个脚本，拿到真实 resource-id / 坐标后再写正式的领取脚本。
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui import UI, fmt_nodes  # noqa: E402
from sms import ImapSmsProvider  # noqa: E402

PKG = "com.greenpoint.android.mc10086.activity"
MAIN = f"{PKG}/com.mc10086.cmcc.base.StartPageActivity"


def step(ui: UI, name: str, sleep: float = 2.0) -> list:
    time.sleep(sleep)
    nodes = ui.dump(name)
    ui.shot(name)
    print(f"\n===== {name} ({len(nodes)} nodes) =====")
    print(fmt_nodes(nodes))
    return nodes


def main() -> int:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("diagnostics")
    ui = UI(out)
    ui.wait_boot()

    apk = Path(sys.argv[2]) if len(sys.argv) > 2 else None
    if apk and apk.exists():
        print("[info] installing", apk)
        print(ui.install(apk))

    ui.launch(MAIN)
    nodes = step(ui, "01_launch", 8)

    # 隐私协议：勾选后点“同意”
    if any("cb_privacy_service" in n.rid for n in nodes):
        ui.tap_rid(nodes, "cb_privacy_service")
        ui.tap_rid(nodes, "btn_agree") or ui.tap_text(nodes, "同意")
        nodes = step(ui, "02_privacy", 5)

    # 版本升级提示：弹窗有时不在 dump 里，按坐标兜底（1080x2280）
    upd = ui.dump("tmp_update")
    if not (ui.tap_text(upd, "暂不更新") or ui.tap_rid(upd, "dialog_btn1")):
        ui.tap(341, 1517)
    nodes = step(ui, "03_after_update", 4)

    # 语言切换弹窗：同样可能不在 dump 里，按坐标点「不再提醒」
    if not any("网龄" in n.text for n in nodes):
        ui.tap(300, 2026)
        nodes = step(ui, "04_language", 4)

    # 首页顶部的「网龄」标签
    if ui.tap_text(nodes, "网龄"):
        nodes = step(ui, "05_wangling_tab", 6)

    # 登录页：手机号 + 协议 + 短信验证码（码从邮箱取）
    if any("user_phoneno_edt" in n.rid for n in nodes):
        import os

        phone = os.environ.get("CMCC_PHONE", "")
        provider = ImapSmsProvider()
        print(f"[info] login page, phone configured={bool(phone)}, mail configured={provider.configured()}")
        if phone and provider.configured():
            ui.tap_rid(nodes, "user_phoneno_edt")
            ui.type_text(phone)
            ui.tap_rid(nodes, "iv_service_protocol_check")
            try:
                baseline = int(provider._get("/latest", {"token": provider.token}).get("ts") or 0)
            except Exception:
                baseline = 0
            ui.tap_rid(nodes, "login_checksms_btn")
            code = provider.wait_for_code("App 登录验证码", timeout=300, after_ts=baseline)
            if code:
                ui.tap_rid(ui.dump("tmp_code"), "user_login_smspassword_edt")
                ui.type_text(code)
                ui.tap_rid(ui.dump("tmp_login"), "one_key_login_btn")
                nodes = step(ui, "06_logged_in", 8)
            else:
                print("[warn] 没收到验证码")
        else:
            print("[warn] 缺少 CMCC_PHONE 或邮箱 secrets，跳过登录")

    # 尝试从首页进入「网龄」入口；找不到就只留首页结构
    nodes = ui.dump("tmp3")
    if ui.tap_text(nodes, "网龄"):
        step(ui, "03_wangling", 5)

    print("\n[done] artifacts at", out.resolve())
    return 0


if __name__ == "__main__":
    sys.exit(main())
