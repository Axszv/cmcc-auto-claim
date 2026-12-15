#!/usr/bin/env python3
"""中国移动 App UI 探测：登录并 dump 网龄活动页的真实控件。"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui import UI, adb, fmt_nodes  # noqa: E402
from sms import ImapSmsProvider  # noqa: E402

PKG = "com.greenpoint.android.mc10086.activity"
MAIN = f"{PKG}/com.mc10086.cmcc.base.StartPageActivity"


def step(ui: UI, name: str, sleep: float = 2.0) -> list:
    time.sleep(sleep)
    nodes = ui.dump(name)
    ui.shot(name)
    print(f"\n===== {name} ({len(nodes)} nodes) =====", flush=True)
    print(fmt_nodes(nodes), flush=True)
    return nodes


def is_login(nodes: list) -> bool:
    return any("user_phoneno_edt" in n.rid for n in nodes)


def has_wangling(nodes: list) -> bool:
    return any("网龄" in n.text for n in nodes)


def is_home(nodes: list) -> bool:
    return (
        any("立即登录" in n.text for n in nodes)
        or any("layout_unlogin" in n.rid for n in nodes)
        or has_wangling(nodes)
    )


def has_dialog(nodes: list) -> bool:
    rids = ("dialog_btn", "cb_privacy_service", "btn_agree", "iv_risk_dialog_close")
    texts = ("暂不更新", "立即体验", "不再提醒", "同意", "尊敬的用户您好")
    return any(any(r in n.rid for r in rids) or any(t in n.text for t in texts) for n in nodes)


def clear_dialogs(ui: UI, nodes: list) -> list:
    """循环清弹窗 / 退广告页，直到回到没有弹窗的首页或登录页。"""
    for i in range(14):
        if is_login(nodes):
            return nodes
        if has_dialog(nodes):
            if ui.tap_rid(nodes, "dialog_btn1") or ui.tap_text(nodes, "暂不更新"):
                pass
            elif ui.tap_rid(nodes, "cb_privacy_service"):
                ui.tap_rid(nodes, "btn_agree") or ui.tap_text(nodes, "同意")
            elif ui.tap_text(nodes, "不再提醒") or ui.tap_text(nodes, "同意"):
                pass
            elif ui.tap_rid(nodes, "iv_risk_dialog_close"):
                pass
            else:
                adb("shell", "input", "keyevent", "4")
        elif is_home(nodes):
            return nodes
        elif ui.tap_rid(nodes, "title_back_btn") or ui.tap_rid(nodes, "title_close_btn"):
            pass
        else:
            adb("shell", "input", "keyevent", "4")
        nodes = step(ui, f"tmp_nav_{i}", 2)
    return nodes


def open_wangling(ui: UI, nodes: list, name: str) -> list:
    if has_wangling(nodes) and ui.tap_text(nodes, "网龄"):
        return step(ui, name, 6)
    # 顶部「网龄」tab 的实测位置（1080x2280）
    ui.tap(704, 205)
    return step(ui, name, 6)


def do_login(ui: UI, nodes: list) -> list | None:
    phone = os.environ.get("CMCC_PHONE", "")
    provider = ImapSmsProvider()
    print(
        f"[info] login page, phone={bool(phone)}, sms_relay={provider.configured()}",
        flush=True,
    )
    if not phone or not provider.configured():
        print("[warn] 缺少 CMCC_PHONE / CMCC_SMS_TOKEN，跳过登录", flush=True)
        return None

    ui.tap_rid(nodes, "user_phoneno_edt")
    ui.type_text(phone)
    ui.tap_rid(nodes, "iv_service_protocol_check")

    try:
        baseline = int(provider._get("/latest", {"token": provider.token}).get("ts") or 0)
    except Exception:
        baseline = 0
    print(f"[info] baseline ts={baseline}", flush=True)

    ui.tap_rid(nodes, "login_checksms_btn")
    code = provider.wait_for_code("App 登录验证码", timeout=300, after_ts=baseline)
    if not code:
        print("[warn] 没收到验证码", flush=True)
        return None

    cur = ui.dump("tmp_code")
    if not ui.tap_rid(cur, "user_login_smspassword_edt"):
        ui.tap(400, 788)
    ui.type_text(code)
    cur = ui.dump("tmp_login")
    if not ui.tap_rid(cur, "one_key_login_btn"):
        ui.tap(540, 1128)
    return step(ui, "06_logged_in", 10)


def main() -> int:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("diagnostics")
    ui = UI(out)
    ui.wait_boot()

    apk = Path(sys.argv[2]) if len(sys.argv) > 2 else None
    if apk and apk.exists():
        print("[info] installing", apk, flush=True)
        print(ui.install(apk), flush=True)

    ui.launch(MAIN)
    nodes = step(ui, "01_launch", 8)
    nodes = clear_dialogs(ui, nodes)

    # 首页的「立即登录」按钮（顶部 tab 不一定有「网龄」）
    if not is_login(nodes) and ui.tap_text(nodes, "立即登录"):
        nodes = step(ui, "05_login_entry", 4)

    # 若仍没进登录页，试试顶部的「网龄」标签
    if not is_login(nodes):
        nodes = open_wangling(ui, nodes, "05_wangling_tab")

    # 新的 dump 里再找一次「立即登录」（前面的 nodes 可能是旧快照）
    if not is_login(nodes) and ui.tap_text(nodes, "立即登录"):
        nodes = step(ui, "05_login_entry", 4)

    if is_login(nodes):
        logged = do_login(ui, nodes)
        if logged:
            nodes = logged
            # 登录后可能回到首页，再进网龄标签
            nodes = open_wangling(ui, nodes, "07_wangling_after_login")

    nodes = ui.dump("tmp_final")
    if not has_wangling(nodes):
        open_wangling(ui, nodes, "08_final_wangling")

    print("\n[done] artifacts at", out.resolve(), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
