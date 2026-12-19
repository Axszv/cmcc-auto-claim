"""测试滑块验证码拖动距离，找到能通过的值。"""
import base64
import os
import sys
from pathlib import Path

import cv2
import numpy as np
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
URL = (
    "https://touch.10086.cn/i/mobile/mycoupons.html"
    "?pageId=99992208111531147&channelId=P00000004912"
)
UA = (
    "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"
)
PHONE = os.environ.get("PHONE", "13611136912")


def slider_data(page):
    return page.evaluate("""() => ({
        bg: document.querySelector('#tianai-captcha-slider-bg-img')?.src || '',
        piece: document.querySelector('#tianai-captcha-slider-move-img')?.src || '',
        bgW: document.querySelector('#tianai-captcha-slider-bg-img')?.getBoundingClientRect().width || 300
    })""")


def solve_once(page, distance):
    data = slider_data(page)
    if not data["bg"] or not data["piece"]:
        print("no slider images", flush=True)
        return False
    bg = cv2.imdecode(np.frombuffer(base64.b64decode(data["bg"].split(",", 1)[1]), np.uint8), cv2.IMREAD_COLOR)
    piece = cv2.imdecode(np.frombuffer(base64.b64decode(data["piece"].split(",", 1)[1]), np.uint8), cv2.IMREAD_UNCHANGED)
    alpha = piece[:, :, 3]
    ys, xs = np.where(alpha > 10)
    if not len(xs):
        return False
    x0 = xs.min()
    hsv = cv2.cvtColor(bg, cv2.COLOR_BGR2HSV)
    gray = ((hsv[:, :, 1] < 40) & (hsv[:, :, 2] > 80) & (hsv[:, :, 2] < 190)).astype(np.uint8) * 255
    n, lab, stats, _ = cv2.connectedComponentsWithStats(gray, 8)
    gap_x = None
    best = 0
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if 1000 < area < 6500 and 50 < w < 130 and 50 < h < 130 and area > best:
            best = area
            gap_x = x
    if gap_x is None:
        print("gap not found", flush=True)
        return False
    scale = data["bgW"] / bg.shape[1]
    real_drag = (gap_x - x0) * scale
    print(f"gap={gap_x} x0={x0} scale={scale} computed={real_drag:.1f} try={distance}", flush=True)
    btn = page.locator("#tianai-captcha-slider-move-btn")
    box = btn.bounding_box()
    sx, sy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(sx, sy)
    page.mouse.down()
    page.mouse.move(sx + distance, sy, steps=30)
    page.wait_for_timeout(400)
    page.mouse.up()
    page.wait_for_timeout(2500)
    ok = page.evaluate("() => document.querySelector('#codeResult')?.value")
    print("result", ok, flush=True)
    return str(ok).lower() == "true"


with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    ctx = browser.new_context(user_agent=UA, viewport={"width": 412, "height": 915}, is_mobile=True, has_touch=True)
    page = ctx.new_page()
    page.goto(URL, wait_until="domcontentloaded", timeout=90000)
    page.wait_for_selector("#p_phone", timeout=30000)
    page.fill("#p_phone", PHONE)
    page.click("#getSMSpwd")
    page.wait_for_timeout(3000)

    for distance in [40, 45, 47.5, 50, 52, 55, 60, 65, 70, 80, 90, 100]:
        if page.locator("#tianai-captcha").count() == 0:
            print("slider gone", flush=True)
            break
        if solve_once(page, distance):
            print("SLIDER OK distance", distance, flush=True)
            break
        page.wait_for_timeout(1500)
        # 失败后滑块会刷新图片，重新点一次获取验证码
        if page.locator("#tianai-captcha").count():
            page.click("#getSMSpwd")
            page.wait_for_timeout(2500)
    browser.close()
