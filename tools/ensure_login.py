"""确保卡券中心登录态有效；失效则自动过天爱滑块 + relay 收码重新登录。

线上 workflow 调用流程：
  python tools/ensure_login.py --phone 13681128743
  - 用当前 state 调一次查询接口，retCode=000000 则直接返回（登录态有效）
  - 返回 500003/not login 则自动重新登录，成功后把新 state 打印到 stdout 供 workflow 写回 Secret

成功退出码 0，失败退出码 1。新 state 写到 --out 指定文件（默认 tools/coupon_center_state.json）。
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import time
from pathlib import Path

import cv2
import numpy as np
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import coupon_api as api  # noqa: E402
from solve_slider import find_gap, human_drag  # noqa: E402

URL = "https://touch.10086.cn/i/mobile/mycoupons.html?pageId=99992208111531147&channelId=P00000004912"
UA = "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"


def state_is_valid(phone: str, state_path: Path) -> bool:
    """用给定 state 调一次查询，判断登录态是否有效。"""
    old = os.environ.get("COUPON_STATE", "")
    os.environ["COUPON_STATE"] = str(state_path)
    try:
        items = api.query_coupons(phone)
        return True
    except Exception as exc:  # noqa: BLE001
        msg = str(exc)
        print(f"[ensure] state invalid: {msg[:160]}", flush=True)
        return False
    finally:
        if old:
            os.environ["COUPON_STATE"] = old
        else:
            os.environ.pop("COUPON_STATE", None)


def login(phone: str, state_out: Path, attempts: int = 10) -> bool:
    """单会话：过滑块 -> relay 收码 -> 填码 -> 保存 state。"""
    start_ts = int(time.time() * 1000)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(
            user_agent=UA, viewport={"width": 412, "height": 915},
            is_mobile=True, has_touch=True,
        )
        page = ctx.new_page()
        checks = []
        page.on(
            "response",
            lambda r: checks.append(r.text()[:200])
            if r.url.rstrip("/").endswith("/check") and "checkUid" not in r.url
            else None,
        )
        page.goto(URL, wait_until="domcontentloaded", timeout=90000)
        page.wait_for_selector("#p_phone", timeout=30000)
        page.fill("#p_phone", phone)

        passed = False
        for i in range(attempts):
            page.click("#getSMSpwd")
            page.wait_for_timeout(2200)
            if page.locator("#tianai-captcha").count() == 0:
                print(f"[ensure] attempt {i}: no slider", flush=True)
                passed = True  # 无需滑块，可能直接进入
                break
            d = page.evaluate("""() => ({
                bg: document.querySelector('#tianai-captcha-slider-bg-img')?.src||'',
                piece: document.querySelector('#tianai-captcha-slider-move-img')?.src||'',
                bgW: document.querySelector('#tianai-captcha-slider-bg-img')?.getBoundingClientRect().width||300
            })""")
            if not d["bg"]:
                continue
            bg = cv2.imdecode(
                np.frombuffer(base64.b64decode(d["bg"].split(",", 1)[1]), np.uint8),
                cv2.IMREAD_COLOR,
            )
            piece = cv2.imdecode(
                np.frombuffer(base64.b64decode(d["piece"].split(",", 1)[1]), np.uint8),
                cv2.IMREAD_UNCHANGED,
            )
            hit = find_gap(bg, piece)
            if not hit:
                continue
            gx, gy, x0, y0, score = hit
            dist = (gx - x0) * (d["bgW"] / bg.shape[1])
            print(f"[ensure] attempt {i}: gap=({gx},{gy}) x0={x0} dist={dist:.1f}", flush=True)
            if dist <= 0 or dist > 250:
                continue
            btn = page.locator("#tianai-captcha-slider-move-btn")
            box = btn.bounding_box()
            before = len(checks)
            human_drag(page, box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, dist)
            page.wait_for_timeout(1800)
            for res in checks[before:]:
                if '"success":true' in res or '"code":200' in res:
                    passed = True
            if passed:
                print(f"[ensure] slider passed on attempt {i}", flush=True)
                break
        if not passed:
            print("[ensure] slider failed all attempts", flush=True)
            browser.close()
            return False

        # 收码：只接受脚本启动后到达的码
        code = ""
        for _ in range(40):
            rec = api.relay_latest()
            ts = int(rec.get("ts") or 0)
            if ts > start_ts and rec.get("code"):
                code = rec["code"]
                print(f"[ensure] sms code {code} from {rec.get('from')}", flush=True)
                break
            time.sleep(3)
        if not code:
            print("[ensure] no sms code", flush=True)
            browser.close()
            return False

        page.evaluate("""() => {
            ['fw','xx'].forEach(id => {
                const e = document.getElementById(id);
                if (e) { e.classList.remove('check_unchk'); e.classList.add('check_chk'); }
            });
        }""")
        page.fill("#p_sms", code)
        try:
            page.click("#submit_bt", timeout=8000)
        except Exception:
            # 滑块通过后 #captcha-box 的 canvas 仍会拦截 pointer events，force 跳过
            page.locator("#submit_bt").click(force=True)
        page.wait_for_timeout(12000)
        ctx.storage_state(path=str(state_out))
        cookies = ctx.cookies("https://touch.10086.cn")
        names = [c["name"] for c in cookies]
        has_sso = "cmccssotoken" in names
        print(f"[ensure] login has_sso={has_sso} cookies={len(names)}", flush=True)
        browser.close()
        return has_sso


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--phone", default=os.environ.get("PHONE", "13681128743"))
    ap.add_argument("--out", default=str(ROOT / "tools" / "coupon_center_state.json"))
    ap.add_argument("--force", action="store_true", help="跳过有效性检查，强制重新登录")
    args = ap.parse_args()
    state_out = Path(args.out)
    state_out.parent.mkdir(parents=True, exist_ok=True)

    if not args.force and state_out.exists() and state_is_valid(args.phone, state_out):
        print("[ensure] state valid, no login needed", flush=True)
        return

    if login(args.phone, state_out):
        # 标记发生了重登，workflow 据此把新 state 写回 Secret
        (ROOT / ".ensure_login_refreshed").write_text("1", encoding="utf-8")
        print(f"[ensure] STATE_FILE={state_out}", flush=True)
        return
    print("[ensure] LOGIN FAILED", flush=True)
    sys.exit(1)


if __name__ == "__main__":
    main()
