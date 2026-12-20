"""自动过天爱滑块 -> 收 relay 验证码 -> 登录卡券中心 -> 保存 state。

一个浏览器会话内完成，避免滑块通过状态丢失。
"""
import base64
import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import coupon_api as api  # noqa: E402

URL = "https://touch.10086.cn/i/mobile/mycoupons.html?pageId=99992208111531147&channelId=P00000004912"
UA = "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"
PHONE = "13681128743"
STATE_OUT = ROOT / "tools" / "states" / "13681128743_coupon.json"


def find_gap(bg, piece):
    a = piece[:, :, 3]
    ys, xs = np.where(a > 10)
    if not len(xs):
        return None
    x0, y0 = xs.min(), ys.min()
    tpl = piece[ys.min():ys.max() + 1, xs.min():xs.max() + 1, :3]
    mask = a[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    res = cv2.matchTemplate(bg, tpl, cv2.TM_CCORR_NORMED, mask=mask)
    lo, hi = max(0, y0 - 12), min(res.shape[0], y0 + 13)
    sub = res[lo:hi, :]
    idx = np.unravel_index(np.argmin(sub), sub.shape)
    return int(idx[1]), lo + int(idx[0]), x0, y0, float(sub[idx])


def human_drag(page, sx, sy, distance):
    page.mouse.move(sx, sy)
    page.mouse.down()
    n = 40
    for i in range(1, n + 1):
        t = i / n
        eased = 1 - (1 - t) ** 2
        page.mouse.move(sx + distance * eased, sy + (1 if i % 7 == 0 else 0))
        page.wait_for_timeout(18 + (i % 3) * 4)
    page.wait_for_timeout(400)
    page.mouse.up()


START_TS = int(time.time() * 1000)

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    ctx = browser.new_context(user_agent=UA, viewport={"width": 412, "height": 915}, is_mobile=True, has_touch=True)
    page = ctx.new_page()
    check_results = []
    page.on("response", lambda r: check_results.append(r.text()[:200])
            if r.url.rstrip("/").endswith("/check") and "checkUid" not in r.url else None)

    page.goto(URL, wait_until="domcontentloaded", timeout=90000)
    page.wait_for_selector("#p_phone", timeout=30000)
    page.fill("#p_phone", PHONE)

    passed = False
    for attempt in range(10):
        page.click("#getSMSpwd")
        page.wait_for_timeout(2500)
        if page.locator("#tianai-captcha").count() == 0:
            print("no slider", flush=True)
            break
        d = page.evaluate("""() => ({
            bg: document.querySelector('#tianai-captcha-slider-bg-img')?.src||'',
            piece: document.querySelector('#tianai-captcha-slider-move-img')?.src||'',
            bgW: document.querySelector('#tianai-captcha-slider-bg-img')?.getBoundingClientRect().width||300
        })""")
        if not d["bg"]:
            continue
        bg = cv2.imdecode(np.frombuffer(base64.b64decode(d["bg"].split(",", 1)[1]), np.uint8), cv2.IMREAD_COLOR)
        piece = cv2.imdecode(np.frombuffer(base64.b64decode(d["piece"].split(",", 1)[1]), np.uint8), cv2.IMREAD_UNCHANGED)
        hit = find_gap(bg, piece)
        if not hit:
            continue
        gx, gy, x0, y0, score = hit
        scale = d["bgW"] / bg.shape[1]
        distance = (gx - x0) * scale
        print(f"attempt {attempt}: gap=({gx},{gy}) x0={x0} y0={y0} dist={distance:.1f}", flush=True)
        if distance <= 0 or distance > 250:
            continue
        btn = page.locator("#tianai-captcha-slider-move-btn")
        box = btn.bounding_box()
        sx, sy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        before = len(check_results)
        human_drag(page, sx, sy, distance)
        page.wait_for_timeout(2200)
        for res in check_results[before:]:
            print("  check", res, flush=True)
            if '"success":true' in res or '"code":200' in res:
                passed = True
        if passed:
            break
    print("slider passed", passed, flush=True)

    if passed:
        # 只接受脚本启动后到达的码
        baseline = START_TS
        print("sms baseline", baseline, "start_ts", flush=True)
        code = ""
        for _ in range(40):
            rec = api.relay_latest()
            ts = int(rec.get("ts") or 0)
            if ts > baseline and rec.get("code"):
                code = rec["code"]
                print("SMS code", code, str(rec.get("text", ""))[:80], flush=True)
                break
            time.sleep(3)
        if code:
            page.evaluate("""() => {
                ['fw','xx'].forEach(id => {
                    const e = document.getElementById(id);
                    if (e) { e.classList.remove('check_unchk'); e.classList.add('check_chk'); }
                });
            }""")
            page.fill("#p_sms", code)
            page.click("#submit_bt")
            page.wait_for_timeout(12000)
            print("url", page.url, flush=True)
            ctx.storage_state(path=str(STATE_OUT))
            ck = ctx.cookies("https://touch.10086.cn")
            names = [c["name"] for c in ck]
            print("state saved", STATE_OUT, flush=True)
            print("has sso", "cmccssotoken" in names, "cookies", len(names), flush=True)
    browser.close()
