"""监听天爱滑块 check 接口响应，判断校验强度与通过判定。"""
import base64

import cv2
import numpy as np
from playwright.sync_api import sync_playwright

URL = "https://touch.10086.cn/i/mobile/mycoupons.html?pageId=99992208111531147&channelId=P00000004912"
UA = "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"
checks = []

with sync_playwright() as p:
    b = p.chromium.launch(headless=True)
    c = b.new_context(user_agent=UA, viewport={"width": 412, "height": 915}, is_mobile=True, has_touch=True)
    pg = c.new_page()

    def on_resp(r):
        if "/check" in r.url or "genCaptcha" in r.url or "sendRandomCode" in r.url:
            try:
                body = r.text()[:300]
            except Exception:
                body = ""
            checks.append((r.status, r.url.split("login.10086.cn")[-1], body))

    def on_req(r):
        if r.url.rstrip("/").endswith("/check") and r.method == "POST":
            from pathlib import Path
            Path(".work/check_request.json").write_text(r.post_data or "", encoding="utf-8")
            checks.append(("REQ", r.url.split("login.10086.cn")[-1], (r.post_data or "")[:300]))

    pg.on("response", on_resp)
    pg.on("request", on_req)
    pg.goto(URL, wait_until="domcontentloaded", timeout=90000)
    pg.wait_for_selector("#p_phone", timeout=30000)
    pg.fill("#p_phone", "13681128743")
    pg.click("#getSMSpwd")
    pg.wait_for_timeout(3000)

    d = pg.evaluate("""() => ({
        bg: document.querySelector('#tianai-captcha-slider-bg-img')?.src||'',
        piece: document.querySelector('#tianai-captcha-slider-move-img')?.src||''
    })""")
    if d["bg"]:
        bg = cv2.imdecode(np.frombuffer(base64.b64decode(d["bg"].split(",", 1)[1]), np.uint8), cv2.IMREAD_COLOR)
        pc = cv2.imdecode(np.frombuffer(base64.b64decode(d["piece"].split(",", 1)[1]), np.uint8), cv2.IMREAD_UNCHANGED)
        cv2.imwrite(".work/s8743_bg2.png", bg)
        cv2.imwrite(".work/s8743_piece2.png", pc)
        print("saved", bg.shape, pc.shape, flush=True)

    btn = pg.locator("#tianai-captcha-slider-move-btn")
    box = btn.bounding_box()
    sx, sy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    pg.mouse.move(sx, sy)
    pg.mouse.down()
    for i in range(1, 31):
        pg.mouse.move(sx + 100 * i / 30, sy)
        pg.wait_for_timeout(15)
    pg.mouse.up()
    pg.wait_for_timeout(2500)
    b.close()

print("\n=== network ===")
for st, u, body in checks:
    print(st, u, "|", body[:200], flush=True)
