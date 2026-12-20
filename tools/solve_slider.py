"""天爱滑块验证码自动求解：带 mask 模板匹配定位提亮缺口 + 人类轨迹滑动。

原理：
- 缺口区域是原图被挖空并叠加半透明层，导致拼图图案与背景图该位置不匹配
- 用拼图块（带 alpha mask）在背景图上做 TM_CCORR_NORMED，最低分位置即缺口
- 缺口 y 与拼图块内容 y0 处于同一垂直带，限定搜索范围提升稳定性
- 拖动距离 = (缺口x - 拼图内容x0) * (显示宽/原图宽)
"""
import base64
import json
import time
from pathlib import Path

import cv2
import numpy as np
from playwright.sync_api import sync_playwright

URL = "https://touch.10086.cn/i/mobile/mycoupons.html?pageId=99992208111531147&channelId=P00000004912"
UA = "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"
PHONE = "13681128743"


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
    """模拟人类：先加速后减速，末段轻微抖动，总时长约 1.2-2s。"""
    page.mouse.move(sx, sy)
    page.mouse.down()
    n = 40
    for i in range(1, n + 1):
        t = i / n
        # ease-out：快起慢停
        eased = 1 - (1 - t) ** 2
        x = sx + distance * eased
        y = sy + (1 if i % 7 == 0 else 0)
        page.mouse.move(x, y)
        page.wait_for_timeout(18 + (i % 3) * 4)
    page.wait_for_timeout(400)
    page.mouse.up()


def main():
    checks = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(user_agent=UA, viewport={"width": 412, "height": 915}, is_mobile=True, has_touch=True)
        page = ctx.new_page()
        page.on("response", lambda r: checks.append((r.url.split("login.10086.cn")[-1], r.text()[:200]))
                if r.url.rstrip("/").endswith("/check") and "checkUid" not in r.url else None)

        page.goto(URL, wait_until="domcontentloaded", timeout=90000)
        page.wait_for_selector("#p_phone", timeout=30000)
        page.fill("#p_phone", PHONE)

        for attempt in range(8):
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
            print(f"attempt {attempt}: gap=({gx},{gy}) x0={x0} y0={y0} score={score:.3f} dist={distance:.1f}", flush=True)
            if distance <= 0 or distance > 250:
                print("  invalid distance, retry", flush=True)
                continue
            btn = page.locator("#tianai-captcha-slider-move-btn")
            box = btn.bounding_box()
            sx, sy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
            human_drag(page, sx, sy, distance)
            page.wait_for_timeout(2500)
            for u, body in checks[-2:]:
                print("  check", body, flush=True)
            if '"success":true' in body or '"code":0' in body or '"code":200' in body:
                print("SLIDER PASSED", flush=True)
                break
        browser.close()


if __name__ == "__main__":
    main()
