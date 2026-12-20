"""滑块算法通用性测试：连续抓多张不同 captcha 的新图，统计一次通过率。"""
import base64

import cv2
import numpy as np
from playwright.sync_api import sync_playwright

from solve_slider import find_gap, human_drag

URL = "https://touch.10086.cn/i/mobile/mycoupons.html?pageId=99992208111531147&channelId=P00000004912"
UA = "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"
PHONE = "13681128743"

results = []
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    ctx = browser.new_context(user_agent=UA, viewport={"width": 412, "height": 915}, is_mobile=True, has_touch=True)
    page = ctx.new_page()
    page.goto(URL, wait_until="domcontentloaded", timeout=90000)
    page.wait_for_selector("#p_phone", timeout=30000)
    page.fill("#p_phone", PHONE)

    for i in range(12):
        page.click("#getSMSpwd")
        page.wait_for_timeout(1800)
        if page.locator("#tianai-captcha").count() == 0:
            print(i, "no slider", flush=True)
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
            print(i, "no hit", flush=True)
            continue
        gx, gy, x0, y0, score = hit
        scale = d["bgW"] / bg.shape[1]
        dist = (gx - x0) * scale
        # 这次 attempt 前先清掉旧响应
        before = len(results)
        btn = page.locator("#tianai-captcha-slider-move-btn")
        box = btn.bounding_box()
        sx, sy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        human_drag(page, sx, sy, dist)
        page.wait_for_timeout(1800)
        # 从 codeResult 和滑块是否消失判断
        ok = page.evaluate("() => document.querySelector('#codeResult')?.value")
        gone = page.locator("#tianai-captcha").count() == 0
        print(i, f"gap=({gx},{gy}) x0={x0} y0={y0} dist={dist:.1f} codeResult={ok} gone={gone}", flush=True)
        results.append((gx, gy, x0, y0, round(dist, 1), ok, gone))
        # reload 页面，确保每张样本是独立 captcha，不受倒计时影响
        page.goto(URL, wait_until="domcontentloaded", timeout=90000)
        page.wait_for_selector("#p_phone", timeout=30000)
        page.fill("#p_phone", PHONE)
    browser.close()

print("\n=== summary ===")
print("total", len(results), "gone", sum(1 for r in results if r[6]))
